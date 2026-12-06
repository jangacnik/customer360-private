"""Entity resolution: link a chat without an order ID to an order (brief 7.2, plan D-09)."""

import json
import re
from collections.abc import Sequence
from datetime import date
from pathlib import Path

from hypothesis import given
from hypothesis import strategies as strategy

from customer360.adapters.redaction import Redactor
from customer360.domain.read_facts import ReadFacts
from customer360.domain.records import ChatTranscriptRecord, SourceRecord
from customer360.domain.result import Err, Ok
from customer360.domain.time_reference import NamedPastMonth, RelativeOffset
from customer360.domain.vocabulary import TimeDirection, TimeReferenceKind, TimeUnit
from customer360.ingestion.entity_resolution import (
    OrderCandidate,
    Resolved,
    Unresolved,
    candidate_from_record,
    describe_resolution,
    resolve_order_reference,
)
from customer360.ingestion.record_parsing import parse_record

EVENTS = json.loads(Path("data/events.json").read_text(encoding="utf-8"))
REDACTOR = Redactor(hash_key="test-hash-key", secret_values=())
CUSTOMER_ID = "CUST-JP-1042"


def load_records() -> list[SourceRecord]:
    records: list[SourceRecord] = []
    for raw in EVENTS["step_1"]:
        match parse_record(raw, REDACTOR):
            case Ok(value=record):
                records.append(record)
            case Err(error=error):
                raise AssertionError(error)
    return records


RECORDS = load_records()
RECORD_BY_ID = {record.id: record for record in RECORDS}


def chat_of(record_id: str) -> ChatTranscriptRecord:
    record = RECORD_BY_ID[record_id]
    assert type(record) is ChatTranscriptRecord
    return record


def candidates_before(chat: ChatTranscriptRecord) -> list[OrderCandidate]:
    found = (
        candidate_from_record(record)
        for record in RECORDS
        if record.customer_id == chat.customer_id and record.observed_at < chat.observed_at
    )
    return [candidate for candidate in found if candidate is not None]


def weeks_ago(quantity: int) -> RelativeOffset:
    return RelativeOffset(
        kind=TimeReferenceKind.RELATIVE_OFFSET,
        quantity=quantity,
        unit=TimeUnit.WEEK,
        direction=TimeDirection.AGO,
    )


SHIBUYA_FACTS = ReadFacts(
    referenced_time=weeks_ago(2),
    referenced_store="the Shibuya store",
    product_words=("prescription", "sunglasses"),
)
REPLACEMENT_FACTS = ReadFacts(
    referenced_time=NamedPastMonth(kind=TimeReferenceKind.NAMED_PAST_MONTH, month=3),
    refers_to_replacement=True,
    product_words=("John", "Dillinger", "Aviators"),
)


def resolved_order_id(chat: ChatTranscriptRecord, facts: ReadFacts) -> str | None:
    match resolve_order_reference(chat, facts, candidates_before(chat)):
        case Resolved(order_id=order_id):
            return order_id
        case Unresolved():
            return None


def test_a_ticket_without_an_order_is_linked_by_time_store_and_product() -> None:
    """Brief 7.2: TCK-902 is linked from its text and date."""
    assert resolved_order_id(chat_of("TCK-902"), SHIBUYA_FACTS) == "ORD-5003"


def test_a_return_of_the_replacement_is_linked_to_the_replacement_order() -> None:
    """Brief 7.2: RTN-101 says 'last March' and 'the replacement'; the replacement order wins."""
    assert resolved_order_id(chat_of("RTN-101"), REPLACEMENT_FACTS) == "ORD-5002"


def test_without_the_replacement_hint_the_original_and_the_replacement_tie() -> None:
    """Plan D-09: an ambiguous text is unresolved. Code never guesses."""
    facts = REPLACEMENT_FACTS.model_copy(update={"refers_to_replacement": False})
    assert resolved_order_id(chat_of("RTN-101"), facts) is None


def test_a_text_that_matches_nothing_is_unresolved() -> None:
    """A chat about a family enquiry has no order, and must not get one."""
    facts = ReadFacts(referenced_store="Ginza", product_words=("reading", "glasses"))
    assert resolved_order_id(chat_of("TCK-1500"), facts) is None


def test_an_order_dated_after_the_chat_is_never_a_candidate() -> None:
    """An order cannot be the subject of a chat that came before it."""
    chat = chat_of("TCK-902")
    later_order = OrderCandidate(
        order_id="ORD-LATER",
        observed_on=chat.observed_at.date().replace(year=2030),
        store_name="Shibuya",
        description="prescription sunglasses",
        replaces_order_id=None,
    )
    outcome = resolve_order_reference(chat, SHIBUYA_FACTS, [later_order])
    assert outcome == Unresolved(ranking=())


def test_a_plural_product_word_matches_the_singular_word_of_the_order() -> None:
    """Variants paraphrase: 'Aviators' in the chat matches 'Aviator' in the order."""
    original = OrderCandidate(
        order_id="ORD-A",
        observed_on=date(2024, 3, 10),
        store_name=None,
        description="Aviator sunglasses",
        replaces_order_id=None,
    )
    facts = ReadFacts(
        product_words=("Aviators", "sunglasses"), referenced_time=REPLACEMENT_FACTS.referenced_time
    )
    outcome = resolve_order_reference(chat_of("RTN-101"), facts, [original])
    assert isinstance(outcome, Resolved)
    assert outcome.order_id == "ORD-A"


@given(permutation=strategy.permutations(range(len(candidates_before(chat_of("RTN-101"))))))
def test_the_result_does_not_depend_on_the_order_of_the_candidates(permutation: list[int]) -> None:
    """Plan D-09: pure and deterministic, so a re-ingest links the same orders (INV-1)."""
    chat = chat_of("RTN-101")
    candidates = candidates_before(chat)
    shuffled: Sequence[OrderCandidate] = [candidates[index] for index in permutation]
    assert resolve_order_reference(chat, REPLACEMENT_FACTS, shuffled) == resolve_order_reference(
        chat, REPLACEMENT_FACTS, candidates
    )


def test_only_orders_become_candidates() -> None:
    """Orders, store purchases and system events can be the subject of a chat."""
    chats = [record for record in RECORDS if type(record) is ChatTranscriptRecord]
    assert all(candidate_from_record(chat) is None for chat in chats)
    replacement = candidate_from_record(RECORD_BY_ID["ORD-5002"])
    assert replacement is not None
    assert replacement.replaces_order_id == "ORD-5001"
    purchase = candidate_from_record(RECORD_BY_ID["ORD-5003"])
    assert purchase is not None
    assert purchase.store_name == "Store-Shibuya"


def test_the_trace_attributes_hold_ids_and_scores_and_no_text() -> None:
    """Brief 7.2 and CLAUDE.md section 6: record how it was resolved, with IDs only."""
    chat = chat_of("TCK-902")
    outcome = resolve_order_reference(chat, SHIBUYA_FACTS, candidates_before(chat))
    attributes = describe_resolution(chat.id, outcome)
    assert attributes["method"] == "scored_candidates"
    assert attributes["record_id"] == "TCK-902"
    assert attributes["resolved_order_id"] == "ORD-5003"
    scored_candidates = attributes["candidates"]
    assert isinstance(scored_candidates, tuple)
    assert scored_candidates[0].startswith("ORD-5003:")
    assert all(re.fullmatch(r"[A-Za-z0-9-]+:\d+", entry) for entry in scored_candidates)


def test_an_unresolved_trace_says_so() -> None:
    """The trace shows that no order was linked, and which candidates were close."""
    chat = chat_of("TCK-1500")
    outcome = resolve_order_reference(chat, ReadFacts(), candidates_before(chat))
    attributes = describe_resolution(chat.id, outcome)
    assert attributes["resolved_order_id"] == ""
