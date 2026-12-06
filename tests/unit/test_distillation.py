"""distill_session: own extraction, traits into the graph, improve() on a derived session."""

import json
from collections.abc import Sequence
from pathlib import Path

from customer360.adapters.clock import FixedClock
from customer360.adapters.llm import ParsedReply, TransportExhausted, TransportFailure
from customer360.adapters.redaction import Redactor
from customer360.domain.catalog import CatalogEntry
from customer360.domain.contract.traits import TraitRecord
from customer360.domain.result import Err, Ok, Result
from customer360.domain.trait_extraction import ExtractedTraits
from customer360.ingestion.event_mapping import MappingError, MissingCustomerProfile
from customer360.ingestion.ingestion_service import StoredTraits
from customer360.sessions.distillation import DistillService, NoTurnsToDistill
from customer360.sessions.session_turns import SessionTurnService, make_session_key
from customer360.sessions.trait_extraction import TraitExtractor
from support_llm import STEP_TIME, RecordingSink, make_client
from support_sessions import MemorySessionStore
from support_traits import GOOD_ANSWER

SESSIONS = json.loads(Path("data/sessions.json").read_text(encoding="utf-8"))
CUSTOMER_ID = "CUST-JP-1042"
SESSION_ID = "SESSION-LINE-88"
RAW_TURNS = SESSIONS[SESSION_ID]["turns"]


class RecordingTraitStore:
    def __init__(self, outcome: Result[StoredTraits, MappingError] | None = None) -> None:
        self.stored: list[Sequence[TraitRecord]] = []
        self._outcome = outcome or Ok(value=StoredTraits(trait_count=0, node_count=0))

    async def store_traits(
        self, customer_id: str, traits: Sequence[TraitRecord]
    ) -> Result[StoredTraits, MappingError]:
        if isinstance(self._outcome, Ok):
            self.stored.append(tuple(traits))
        return self._outcome


async def make_service(
    outcomes: Sequence[object], trait_store: RecordingTraitStore | None = None
) -> tuple[DistillService, MemorySessionStore, RecordingTraitStore]:
    session_store = MemorySessionStore()
    llm_client, _, _, _ = make_client(outcomes)
    clock = FixedClock(STEP_TIME)
    turns = SessionTurnService(
        store=session_store,
        redactor=Redactor(hash_key="test-hash-key", secret_values=()),
        catalog={"AU2090T-1A": CatalogEntry(sku="AU2090T-1A")},
        trace_sink=RecordingSink(),
        clock=clock,
    )
    for raw_turn in RAW_TURNS:
        await turns.record_session_turn(CUSTOMER_ID, SESSION_ID, raw_turn)
    traits = trait_store or RecordingTraitStore()
    service = DistillService(
        turns=turns,
        extractor=TraitExtractor(client=llm_client, clock=clock),
        traits=traits,
        improver=session_store,
    )
    return service, session_store, traits


def good_reply() -> ParsedReply[ExtractedTraits]:
    return ParsedReply(value=GOOD_ANSWER, input_tokens=100, output_tokens=50)


async def test_distill_returns_the_six_traits_and_stores_them_once() -> None:
    """D1: six traits with provenance, discarded turn 4, and the traits are in the graph."""
    service, _, trait_store = await make_service([good_reply()])
    match await service.distill_session(CUSTOMER_ID, SESSION_ID):
        case Ok(value=result):
            assert len(result.traits) == 6
            assert [turn.turn_ref for turn in result.discarded_turns] == ["SESSION-LINE-88#4"]
        case Err(error=error):
            raise AssertionError(error)
    [stored_traits] = trait_store.stored
    assert len(stored_traits) == 6


async def test_improve_runs_on_a_derived_session_that_holds_only_the_kept_turns() -> None:
    """Brief option (a): small talk never reaches the improve stage."""
    service, session_store, _ = await make_service([good_reply()])
    await service.distill_session(CUSTOMER_ID, SESSION_ID)
    derived_key = f"{make_session_key(CUSTOMER_ID, SESSION_ID)}:distilled"
    assert session_store.improved_session_keys == [derived_key]
    derived = [json.loads(line) for line in session_store.lines_by_key[derived_key]]
    assert [turn["turn_ref"] for turn in derived] == [
        "SESSION-LINE-88#1",
        "SESSION-LINE-88#2",
        "SESSION-LINE-88#3",
    ]
    assert "umbrella" not in " ".join(session_store.lines_by_key[derived_key])
    assert derived[1]["trait_keys"] == [
        "avoid_metal_nose_pads",
        "frame_preference",
        "screen_glare_fatigue",
    ]


async def test_the_live_session_itself_is_never_improved() -> None:
    """Brief 4: improve() must not bridge a live session into permanent memory."""
    service, session_store, _ = await make_service([good_reply()])
    await service.distill_session(CUSTOMER_ID, SESSION_ID)
    assert make_session_key(CUSTOMER_ID, SESSION_ID) not in session_store.improved_session_keys


async def test_a_second_distill_does_not_write_the_derived_turns_again() -> None:
    """INV-1: the same session gives the same derived session."""
    service, session_store, _ = await make_service([good_reply(), good_reply()])
    await service.distill_session(CUSTOMER_ID, SESSION_ID)
    await service.distill_session(CUSTOMER_ID, SESSION_ID)
    derived_key = f"{make_session_key(CUSTOMER_ID, SESSION_ID)}:distilled"
    assert len(session_store.lines_by_key[derived_key]) == 3


async def test_an_llm_failure_stores_nothing_and_does_not_improve() -> None:
    """Plan D-12: fail closed."""
    service, session_store, trait_store = await make_service([TransportFailure(reason="x")] * 4)
    outcome = await service.distill_session(CUSTOMER_ID, SESSION_ID)
    assert outcome == Err(error=TransportExhausted(attempts=4))
    assert trait_store.stored == []
    assert session_store.improved_session_keys == []


async def test_a_trait_store_error_stops_before_improve() -> None:
    """The graph must hold the traits before any derived session is written."""
    failing = RecordingTraitStore(Err(error=MissingCustomerProfile()))
    service, session_store, _ = await make_service([good_reply()], failing)
    outcome = await service.distill_session(CUSTOMER_ID, SESSION_ID)
    assert outcome == Err(error=MissingCustomerProfile())
    assert session_store.improved_session_keys == []


async def test_a_session_without_turns_is_an_error() -> None:
    """A customer cannot distill the session of another customer: the key holds the customer."""
    service, _, _ = await make_service([good_reply()])
    outcome = await service.distill_session("CUST-JP-2077", SESSION_ID)
    assert outcome == Err(error=NoTurnsToDistill())
