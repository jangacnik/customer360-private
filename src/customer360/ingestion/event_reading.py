# ======================================================================
# STUDY NOTES (local study branch only, not for main)
# ======================================================================
# WHAT: The event reader: one LLM call per record with free text, returning typed ReadFacts.
# WHY: Key facts exist only in text. The LLM extracts; event_mapping.py decides what the facts may
#   set.
# FITS IN: ingestion_service.ingest_event step 2. 23 calls per full run, the largest share.
# ======================================================================

"""Event reading: the LLM extracts typed facts from record text. Code decides what they set."""

import hashlib
from typing import assert_never

from customer360.adapters.llm import LlmError, LlmRequest, StructuredLlmClient
from customer360.domain.read_facts import ReadFacts
from customer360.domain.records import (
    ChatTranscriptRecord,
    CustomerProfileRecord,
    OrderRecord,
    RefundEventRecord,
    ServiceLogRecord,
    SourceRecord,
    StorePurchaseRecord,
    SubscriptionStatusEventRecord,
    SystemEventRecord,
)
from customer360.domain.result import Err, Ok, Result
from customer360.domain.span import TraceId
from customer360.domain.vocabulary import LlmPurpose

# NOTE: 'Fill a field only when the text says it' and 'never compute a date': the LLM gives
#   offsets, code does date maths.
READER_INSTRUCTIONS = (
    "Read the record text. Fill a field only when the text says it. "
    "Use null or false when the text is silent. "
    "Give a relative time as an offset (quantity, unit, direction) and never compute a date. "
    "Give an amount in whole yen. "
    "Give the language of the customer's own words as an ISO 639-1 code."
)


def free_text_of(record: SourceRecord) -> str | None:
    match record:
        case CustomerProfileRecord():
            return None
        case ChatTranscriptRecord():
            return record.log
        case (
            OrderRecord()
            | StorePurchaseRecord()
            | SystemEventRecord()
            | ServiceLogRecord()
            | RefundEventRecord()
            | SubscriptionStatusEventRecord()
        ):
            return record.details
        case _:
            assert_never(record)


class EventReader:
    def __init__(self, client: StructuredLlmClient) -> None:
        self._client = client
        self._facts_by_content_hash: dict[str, ReadFacts] = {}

    async def read(self, record: SourceRecord, trace_id: TraceId) -> Result[ReadFacts, LlmError]:
        free_text = free_text_of(record)
        if free_text is None:
            return Ok(value=ReadFacts())
        # NOTE: Memo by content hash, so a re-ingest (INV-1) makes no LLM call and gets the same
        #   facts.
        # ISSUE: The memo is in memory only; it is lost when the process restarts. Fine for one
        #   eval run, not for a service.
        content_hash = hashlib.sha256(record.model_dump_json().encode("utf-8")).hexdigest()
        known_facts = self._facts_by_content_hash.get(content_hash)
        if known_facts is not None:
            return Ok(value=known_facts)
        request = LlmRequest(
            purpose=LlmPurpose.EVENT_READER,
            instructions=READER_INSTRUCTIONS,
            # NOTE: The text goes in a delimited data field, which the prompt marks as data, not
            #   instructions (injection defence).
            untrusted_data=free_text,
            customer_id=record.customer_id,
            trace_id=trace_id,
        )
        match await self._client.parse(request, ReadFacts):
            case Ok(value=reply):
                # STATE EDGE: the memo keeps the facts of one run, so a re-ingest reads the same.
                self._facts_by_content_hash[content_hash] = reply.value
                return Ok(value=reply.value)
            case Err(error=error):
                return Err(error=error)
