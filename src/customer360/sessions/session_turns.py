# ======================================================================
# STUDY NOTES (local study branch only, not for main)
# ======================================================================
# WHAT: record_session_turn and read_session_turns.
# WHY: Brief 4: live turns go to remember(..., self_improvement=False), never to permanent memory.
#   Cognee entries have no speaker field, so each turn is stored as one JSON line with turn_ref,
#   speaker, time, text and attachments.
# FITS IN: eval steps 2, 4 and 9 record turns; query360 reads a session only when active_session_id
#   is set; distill reads the whole session.
# ======================================================================

"""Write and read redacted session turns in the Cognee session cache.

A turn is one JSON line with its turn_ref, speaker, time, text and attached catalog record. The
key is `<customer_id>:<session_id>`, and the service builds it from the caller's customer, so a
customer can never read the session of another customer. A live session is never bridged into the
graph.
"""

import re
import time
from collections.abc import Mapping
from typing import Protocol, assert_never

from pydantic import TypeAdapter

from customer360.adapters.clock import Clock
from customer360.adapters.identifiers import are_plain_identifiers
from customer360.adapters.redaction import Redactor
from customer360.adapters.validation import validate_data, validate_json_text
from customer360.domain.catalog import CatalogEntry
from customer360.domain.contract.base import ContractModel
from customer360.domain.result import Err, Ok, Result
from customer360.domain.session import RawSessionTurn, SessionTurn
from customer360.domain.span import (
    Span,
    SpanAttributeValue,
    SpanSink,
    TraceId,
    new_span_id,
    new_trace_id,
)
from customer360.domain.vocabulary import SpanKind

RAW_TURN_ADAPTER: TypeAdapter[RawSessionTurn] = TypeAdapter(RawSessionTurn)
SESSION_TURN_ADAPTER: TypeAdapter[SessionTurn] = TypeAdapter(SessionTurn)
MILLISECONDS_PER_SECOND = 1000
# NOTE: turn_ref must look like '<session_id>#<number>'. A free-form ref could carry text or a
#   phone number into traces.
MAX_TURN_NUMBER_DIGITS = 6  # a turn number this short cannot hold a phone number


class SessionEntryStore(Protocol):
    async def write_session_entry(
        self, customer_id: str, session_key: str, json_line: str
    ) -> None: ...

    async def read_session_entries(self, customer_id: str, session_key: str) -> tuple[str, ...]: ...


class InvalidTurn(ContractModel):
    """Field paths and error types only. Never the text."""

    problems: str


class InvalidTurnReference(ContractModel):
    """The turn_ref is not the ID of the session, a hash and a number."""


class InvalidIdentifier(ContractModel):
    """A customer ID or session ID that is not a plain ID. It could carry personal data."""


type SessionTurnError = InvalidTurn | InvalidTurnReference | InvalidIdentifier


# NOTE: Key is '<customer_id>:<session_id>'. A spike showed Cognee session reads do not check the
#   dataset, so the customer ID in the key is what keeps sessions apart.
def make_session_key(customer_id: str, session_id: str) -> str:
    return f"{customer_id}:{session_id}"


class SessionTurnService:
    def __init__(
        self,
        *,
        store: SessionEntryStore,
        redactor: Redactor,
        catalog: Mapping[str, CatalogEntry],
        trace_sink: SpanSink,
        clock: Clock,
    ) -> None:
        self._store = store
        self._redactor = redactor
        self._catalog = catalog
        self._trace_sink = trace_sink
        self._clock = clock

    # NOTE: Validate -> check turn_ref -> redact text -> replace attachment SKU with its catalog
    #   record -> store one JSON line -> session_write span. No LLM, no graph write.
    async def record_session_turn(
        self, customer_id: str, session_id: str, raw_turn: Mapping[str, object]
    ) -> Result[SessionTurn, SessionTurnError]:
        if not are_plain_identifiers(self._redactor, customer_id, session_id):
            return Err(error=InvalidIdentifier())
        raw_outcome = validate_data(RAW_TURN_ADAPTER, raw_turn)
        match raw_outcome:
            case Err(error=problems):
                return Err(error=InvalidTurn(problems=problems.summary))
            case Ok(value=raw):
                pass
            case _:
                assert_never(raw_outcome)
        if not re.fullmatch(
            rf"{re.escape(session_id)}#[0-9]{{1,{MAX_TURN_NUMBER_DIGITS}}}", raw.turn_ref
        ):
            return Err(error=InvalidTurnReference())
        turn = SessionTurn(
            turn_ref=raw.turn_ref,
            observed_at=raw.observed_at,
            speaker=raw.speaker,
            text=self._redactor.redact_text(raw.text, customer_id),
            catalog_records=tuple(
                self._catalog.get(attachment.sku)
                or CatalogEntry(sku=self._redactor.redact_text(attachment.sku, customer_id))
                for attachment in raw.attachments
            ),
        )
        timer_start = time.perf_counter()
        await self._store.write_session_entry(
            customer_id, make_session_key(customer_id, session_id), turn.model_dump_json()
        )
        self._write_span(
            SpanKind.SESSION_WRITE,
            new_trace_id(),
            timer_start,
            {
                "customer_id": customer_id,
                "session_id": session_id,
                "turn_ref": turn.turn_ref,
                "speaker": turn.speaker.value,
            },
        )
        return Ok(value=turn)

    # NOTE: Parses every stored JSON line back to a SessionTurn. One bad line fails the whole read
    #   (fail closed).
    async def read_session_turns(
        self, customer_id: str, session_id: str, trace_id: TraceId
    ) -> Result[tuple[SessionTurn, ...], InvalidTurn | InvalidIdentifier]:
        if not are_plain_identifiers(self._redactor, customer_id, session_id):
            return Err(error=InvalidIdentifier())
        timer_start = time.perf_counter()
        entries = await self._store.read_session_entries(
            customer_id, make_session_key(customer_id, session_id)
        )
        turns: list[SessionTurn] = []
        for entry in entries:
            turn_outcome = validate_json_text(SESSION_TURN_ADAPTER, entry)
            match turn_outcome:
                case Ok(value=turn):
                    turns.append(turn)
                case Err(error=problems):
                    return Err(error=InvalidTurn(problems=problems.summary))
                case _:
                    assert_never(turn_outcome)
        self._write_span(
            SpanKind.SESSION_READ,
            trace_id,
            timer_start,
            {"customer_id": customer_id, "session_id": session_id, "turn_count": len(turns)},
        )
        return Ok(value=tuple(turns))

    def _write_span(
        self,
        kind: SpanKind,
        trace_id: TraceId,
        timer_start: float,
        attributes: Mapping[str, SpanAttributeValue],
    ) -> None:
        self._trace_sink.write(
            Span(
                trace_id=trace_id,
                span_id=new_span_id(),
                name=kind,
                start_time=self._clock.now(),
                duration_ms=round((time.perf_counter() - timer_start) * MILLISECONDS_PER_SECOND),
                attributes=attributes,
            )
        )
