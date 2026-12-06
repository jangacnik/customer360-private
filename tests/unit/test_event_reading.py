"""Event reading: the LLM extracts typed facts from record text; code decides (plan D-09)."""

import json
from pathlib import Path

from openai import pydantic_function_tool

from customer360.adapters.llm import DATA_END, DATA_START, ParsedReply, TransportFailure
from customer360.adapters.redaction import Redactor
from customer360.domain.answer import AnswerText
from customer360.domain.query_plan import QueryPlan
from customer360.domain.read_facts import ReadFacts
from customer360.domain.records import SourceRecord
from customer360.domain.result import Err, Ok
from customer360.domain.span import new_trace_id
from customer360.domain.time_reference import NamedPastMonth, RelativeOffset
from customer360.domain.trait_extraction import ExtractedTraits
from customer360.domain.vocabulary import (
    FulfilmentState,
    SpanKind,
    TimeDirection,
    TimeReferenceKind,
    TimeUnit,
)
from customer360.ingestion.event_reading import EventReader
from customer360.ingestion.record_parsing import parse_record
from support_llm import make_client

EVENTS = json.loads(Path("data/events.json").read_text(encoding="utf-8"))
RAW_BY_ID: dict[str, dict[str, object]] = {
    str(raw["id"]): raw for raw in [*EVENTS["step_1"], *EVENTS["step_7"]]
}
REDACTOR = Redactor(hash_key="test-hash-key", secret_values=())


def load_record(record_id: str) -> SourceRecord:
    match parse_record(RAW_BY_ID[record_id], REDACTOR):
        case Ok(value=record):
            return record
        case Err(error=error):
            raise AssertionError(error)


def scripted_facts(facts: ReadFacts) -> ParsedReply[ReadFacts]:
    return ParsedReply(value=facts, input_tokens=100, output_tokens=20)


async def test_a_profile_has_no_free_text_and_costs_no_llm_call() -> None:
    """Plan D-09: only text is read. A profile holds structured fields."""
    client, transport, sink, _ = make_client([])
    read_outcome = await EventReader(client).read(load_record("CUST-JP-1042"), new_trace_id())
    assert read_outcome == Ok(value=ReadFacts())
    assert transport.calls == []
    assert sink.spans == []


async def test_the_details_text_goes_to_the_llm_as_delimited_data() -> None:
    """CLAUDE.md section 4: record text is data, never instructions."""
    client, transport, _, _ = make_client([scripted_facts(ReadFacts())])
    await EventReader(client).read(load_record("ORD-5003"), new_trace_id())
    [(_, messages)] = transport.calls
    user_message = messages[1].content
    assert user_message.startswith(DATA_START)
    assert user_message.endswith(DATA_END)
    assert "RX-2024-01" in user_message


async def test_a_chat_log_goes_to_the_llm_with_contact_data_tokenized() -> None:
    """Brief 6.6: nothing leaves the process with a raw phone number."""
    client, transport, _, _ = make_client([scripted_facts(ReadFacts())])
    await EventReader(client).read(load_record("TCK-1500"), new_trace_id())
    [(_, messages)] = transport.calls
    assert "Care+" in messages[1].content
    assert "1234" not in messages[1].content


async def test_the_read_facts_come_back_unchanged_and_the_span_is_an_event_reader_span() -> None:
    """Brief 6.6: the event reader writes an llm_parse span with its own purpose."""
    facts = ReadFacts(fulfilment_state=FulfilmentState.DELIVERED, amount_jpy=13000)
    client, _, sink, _ = make_client([scripted_facts(facts)])
    read_outcome = await EventReader(client).read(load_record("ORD-5001"), new_trace_id())
    assert read_outcome == Ok(value=facts)
    [span] = sink.spans
    assert span.name == SpanKind.LLM_PARSE
    assert span.attributes["purpose"] == "event_reader"


async def test_the_same_record_is_read_once_and_a_second_record_is_read_again() -> None:
    """Plan D-09 and INV-1: memoized by content, so a re-ingest reads the same facts."""
    first_facts = ReadFacts(amount_jpy=13000)
    client, transport, _, _ = make_client(
        [scripted_facts(first_facts), scripted_facts(ReadFacts())]
    )
    reader = EventReader(client)
    first = await reader.read(load_record("ORD-5001"), new_trace_id())
    again = await reader.read(load_record("ORD-5001"), new_trace_id())
    other = await reader.read(load_record("ORD-5003"), new_trace_id())
    assert first == again == Ok(value=first_facts)
    assert other == Ok(value=ReadFacts())
    assert len(transport.calls) == 2


async def test_an_error_is_returned_and_not_remembered() -> None:
    """Plan D-12: fail closed; a later read of the same record asks the LLM again."""
    outcomes = [TransportFailure(reason="timeout")] * 4 + [scripted_facts(ReadFacts(amount_jpy=1))]
    client, transport, _, _ = make_client(outcomes)
    reader = EventReader(client)
    failed = await reader.read(load_record("ORD-5001"), new_trace_id())
    retried = await reader.read(load_record("ORD-5001"), new_trace_id())
    assert isinstance(failed, Err)
    assert retried == Ok(value=ReadFacts(amount_jpy=1))
    assert len(transport.calls) == 5


def test_the_facts_schema_is_valid_for_openai_structured_output() -> None:
    """Plan D-12: a schema the API refuses would fail on the first live call."""
    assert pydantic_function_tool(ReadFacts)["function"]["name"] == "ReadFacts"


def test_a_reply_with_time_references_validates_into_typed_references() -> None:
    """Plan D-09: the LLM gives an offset or a month name, never a computed date."""
    facts = ReadFacts.model_validate(
        {
            "referenced_time": {
                "kind": "relative_offset",
                "quantity": 2,
                "unit": "week",
                "direction": "ago",
            },
            "lasik_reference": {"kind": "named_past_month", "month": 3},
        }
    )
    assert facts.referenced_time == RelativeOffset(
        kind=TimeReferenceKind.RELATIVE_OFFSET,
        quantity=2,
        unit=TimeUnit.WEEK,
        direction=TimeDirection.AGO,
    )
    assert facts.lasik_reference == NamedPastMonth(kind=TimeReferenceKind.NAMED_PAST_MONTH, month=3)


def test_no_llm_output_schema_uses_one_of() -> None:
    """The live API refuses `oneOf` in a strict schema (it takes `anyOf`). Check every output."""
    for output_type in (ReadFacts, QueryPlan, AnswerText, ExtractedTraits):
        schema = json.dumps(pydantic_function_tool(output_type)["function"])
        assert "oneOf" not in schema, output_type.__name__
