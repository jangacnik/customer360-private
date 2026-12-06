"""Session turns: redacted JSON lines under the key customer:session (brief 6.3, INV-4)."""

import json
from pathlib import Path

from customer360.adapters.clock import FixedClock
from customer360.adapters.redaction import Redactor
from customer360.domain.catalog import CatalogEntry
from customer360.domain.result import Err, Ok
from customer360.domain.span import Span, new_trace_id
from customer360.domain.vocabulary import SpanKind, Speaker
from customer360.sessions.session_turns import (
    InvalidIdentifier,
    InvalidTurn,
    InvalidTurnReference,
    SessionTurnService,
    make_session_key,
)
from support_llm import STEP_TIME, RecordingSink
from support_sessions import MemorySessionStore

SESSIONS = json.loads(Path("data/sessions.json").read_text(encoding="utf-8"))
CATALOG_RAW = json.loads(Path("data/catalog.json").read_text(encoding="utf-8"))
CATALOG = {
    sku: CatalogEntry.model_validate(entry)
    for sku, entry in CATALOG_RAW.items()
    if not sku.startswith("_")
}
CUSTOMER_ID = "CUST-JP-1042"
LIVE_SESSION_ID = "SESSION-GINZA-LIVE-99"


def make_service() -> tuple[SessionTurnService, MemorySessionStore, list[Span]]:
    store, sink = MemorySessionStore(), RecordingSink()
    service = SessionTurnService(
        store=store,
        redactor=Redactor(hash_key="test-hash-key", secret_values=()),
        catalog=CATALOG,
        trace_sink=sink,
        clock=FixedClock(STEP_TIME),
    )
    return service, store, sink.spans


def live_turn(number: int) -> dict[str, object]:
    return SESSIONS[LIVE_SESSION_ID]["turns"][number - 1]


async def test_a_turn_is_one_json_line_under_the_key_customer_and_session() -> None:
    """Brief 4: one JSON line per turn with turn_ref, speaker, time and text."""
    service, store, _ = make_service()
    outcome = await service.record_session_turn(CUSTOMER_ID, LIVE_SESSION_ID, live_turn(1))
    assert isinstance(outcome, Ok)
    [line] = store.lines_by_key[make_session_key(CUSTOMER_ID, LIVE_SESSION_ID)]
    stored = json.loads(line)
    assert stored["turn_ref"] == "SESSION-GINZA-LIVE-99#1"
    assert stored["speaker"] == "customer"
    assert stored["observed_at"] == "2026-12-03T14:10:00+09:00"
    assert make_session_key(CUSTOMER_ID, LIVE_SESSION_ID) == f"{CUSTOMER_ID}:{LIVE_SESSION_ID}"


async def test_a_phone_number_in_a_turn_is_tokenized_before_it_is_stored() -> None:
    """Brief 6.6: nothing is stored with a raw phone number or email."""
    service, store, _ = make_service()
    turn = {**live_turn(2), "text": "Call me on 090-1234-5678 or mail a@example.com."}
    await service.record_session_turn(CUSTOMER_ID, LIVE_SESSION_ID, turn)
    [line] = store.lines_by_key[make_session_key(CUSTOMER_ID, LIVE_SESSION_ID)]
    assert "1234" not in line
    assert "a@example.com" not in line
    assert "[PHONE:" in line
    assert "[EMAIL:" in line


async def test_the_catalog_record_of_an_attachment_is_stored_with_the_turn() -> None:
    """Brief 8 step 4: the catalog record is attached to the first turn."""
    service, store, _ = make_service()
    await service.record_session_turn(CUSTOMER_ID, LIVE_SESSION_ID, live_turn(1))
    [line] = store.lines_by_key[make_session_key(CUSTOMER_ID, LIVE_SESSION_ID)]
    [catalog_record] = json.loads(line)["catalog_records"]
    assert catalog_record["sku"] == "AU2090T-1A"
    assert catalog_record["published_material"] == "Resin"
    assert catalog_record["nose_pad_spec"] == "Asian fit"


async def test_a_sku_that_is_not_in_the_catalog_is_attached_with_unverified_facts() -> None:
    """Brief 7: a missing catalog field means unverified (null), never a guess."""
    service, store, _ = make_service()
    turn = {**live_turn(1), "attachments": [{"type": "catalog_record", "sku": "UNKNOWN-1"}]}
    await service.record_session_turn(CUSTOMER_ID, LIVE_SESSION_ID, turn)
    [line] = store.lines_by_key[make_session_key(CUSTOMER_ID, LIVE_SESSION_ID)]
    [catalog_record] = json.loads(line)["catalog_records"]
    assert catalog_record["sku"] == "UNKNOWN-1"
    assert catalog_record["published_material"] is None


async def test_a_turn_of_another_session_is_an_error_and_is_not_stored() -> None:
    """INV-4: a turn_ref names its session, so a turn cannot slip into another session."""
    service, store, _ = make_service()
    outcome = await service.record_session_turn(CUSTOMER_ID, "SESSION-OTHER-1", live_turn(1))
    assert outcome == Err(error=InvalidTurnReference())
    assert store.lines_by_key == {}


async def test_a_turn_ref_must_be_the_session_id_a_hash_and_a_number() -> None:
    """CLAUDE.md section 6: the turn_ref is stored as it is, so it must hold no free text."""
    service, store, _ = make_service()
    for bad_ref in (
        "SESSION-GINZA-LIVE-99#090-1234-5678",
        "SESSION-GINZA-LIVE-99#",
        "SESSION-GINZA-LIVE-99#1 and more",
        "SESSION-GINZA-LIVE-99#09012345678",
    ):
        turn = {**live_turn(1), "turn_ref": bad_ref}
        outcome = await service.record_session_turn(CUSTOMER_ID, LIVE_SESSION_ID, turn)
        assert outcome == Err(error=InvalidTurnReference())
    assert store.lines_by_key == {}


async def test_a_sku_that_looks_like_a_phone_number_is_tokenized_before_it_is_stored() -> None:
    """CLAUDE.md section 6: an attachment SKU is caller text, so the redaction covers it."""
    service, store, _ = make_service()
    attachment = {"type": "catalog_record", "sku": "090-1234-5678"}
    turn = {**live_turn(1), "attachments": [attachment]}
    await service.record_session_turn(CUSTOMER_ID, LIVE_SESSION_ID, turn)
    [line] = store.lines_by_key[make_session_key(CUSTOMER_ID, LIVE_SESSION_ID)]
    assert "1234" not in line
    assert "[PHONE:" in line


async def test_a_bad_turn_is_an_error_that_never_carries_the_text() -> None:
    """CLAUDE.md section 6: an error holds field paths and error types, never free text."""
    service, store, _ = make_service()
    turn = {**live_turn(1), "speaker": "robot", "text": "a private sentence"}
    outcome = await service.record_session_turn(CUSTOMER_ID, LIVE_SESSION_ID, turn)
    assert isinstance(outcome, Err)
    assert isinstance(outcome.error, InvalidTurn)
    assert "speaker" in outcome.error.problems
    assert "private" not in outcome.error.problems
    assert store.lines_by_key == {}


async def test_the_turns_are_read_back_in_order_and_only_for_the_own_customer() -> None:
    """INV-4 and brief 5.1: a customer reads only the session under its own key."""
    service, _, _ = make_service()
    await service.record_session_turn(CUSTOMER_ID, LIVE_SESSION_ID, live_turn(1))
    await service.record_session_turn(CUSTOMER_ID, LIVE_SESSION_ID, live_turn(2))
    match await service.read_session_turns(CUSTOMER_ID, LIVE_SESSION_ID, new_trace_id()):
        case Ok(value=turns):
            assert [turn.turn_ref for turn in turns] == [
                "SESSION-GINZA-LIVE-99#1",
                "SESSION-GINZA-LIVE-99#2",
            ]
            assert turns[0].speaker == Speaker.CUSTOMER
        case Err(error=error):
            raise AssertionError(error)
    assert await service.read_session_turns("CUST-JP-2077", LIVE_SESSION_ID, new_trace_id()) == Ok(
        value=()
    )


async def test_a_write_and_a_read_each_leave_one_span_with_ids_and_counts() -> None:
    """Brief 6.6: the kinds session_write and session_read, with IDs and counts and no text."""
    service, _, spans = make_service()
    await service.record_session_turn(CUSTOMER_ID, LIVE_SESSION_ID, live_turn(1))
    await service.read_session_turns(CUSTOMER_ID, LIVE_SESSION_ID, new_trace_id())
    write_span, read_span = spans
    assert write_span.name == SpanKind.SESSION_WRITE
    assert write_span.attributes == {
        "customer_id": CUSTOMER_ID,
        "session_id": LIVE_SESSION_ID,
        "turn_ref": "SESSION-GINZA-LIVE-99#1",
        "speaker": "customer",
    }
    assert read_span.name == SpanKind.SESSION_READ
    assert read_span.attributes == {
        "customer_id": CUSTOMER_ID,
        "session_id": LIVE_SESSION_ID,
        "turn_count": 1,
    }


async def test_an_identifier_that_is_not_a_plain_id_is_an_error_and_nothing_is_stored() -> None:
    """CLAUDE.md section 6: the IDs reach the session key and the span, so they hold no PII."""
    service, store, spans = make_service()
    for customer_id, session_id in (
        (CUSTOMER_ID, "09012345678"),
        (CUSTOMER_ID, "SESSION 1 call me"),
        ("090-1234-5678", LIVE_SESSION_ID),
        ("a@example.com", LIVE_SESSION_ID),
        (CUSTOMER_ID, ""),
    ):
        turn = {**live_turn(1), "turn_ref": f"{session_id}#1"}
        outcome = await service.record_session_turn(customer_id, session_id, turn)
        assert outcome == Err(error=InvalidIdentifier()), (customer_id, session_id)
        read = await service.read_session_turns(customer_id, session_id, new_trace_id())
        assert read == Err(error=InvalidIdentifier()), (customer_id, session_id)
    assert store.lines_by_key == {}
    assert spans == []
