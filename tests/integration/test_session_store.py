"""Session store on real Cognee: turns in the session cache, never in the graph (needs the key)."""

import json
from pathlib import Path

import pytest
import pytest_asyncio
from support_llm import STEP_TIME, RecordingSink

from customer360.adapters.clock import FixedClock
from customer360.adapters.cognee_store import CogneeStore
from customer360.adapters.redaction import Redactor
from customer360.domain.catalog import CatalogEntry
from customer360.domain.result import Err, Ok
from customer360.domain.span import new_trace_id
from customer360.sessions.session_turns import SessionTurnService
from support_graph import EVENTS, STEP_ONE, build_graph, ingest

pytestmark = [pytest.mark.cognee, pytest.mark.asyncio(loop_scope="module")]
SESSIONS = json.loads(Path("data/sessions.json").read_text(encoding="utf-8"))
CUSTOMER_ID = "CUST-JP-1042"
OTHER_CUSTOMER_ID = "CUST-JP-2077"
LIVE_SESSION_ID = "SESSION-GINZA-LIVE-99"
EVENTS_OF_OTHER = ingest(EVENTS["step_1"][21:24])
CATALOG = {"AU2090T-1A": CatalogEntry(sku="AU2090T-1A", published_material="Resin")}


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def store() -> CogneeStore:
    cognee_store = CogneeStore()
    await cognee_store.reset()
    await cognee_store.add_graph(CUSTOMER_ID, build_graph(STEP_ONE).nodes)
    return cognee_store


def make_service(store: CogneeStore) -> SessionTurnService:
    redactor = Redactor(hash_key="test-hash-key", secret_values=())
    return SessionTurnService(
        store=store,
        redactor=redactor,
        catalog=CATALOG,
        trace_sink=RecordingSink(),
        clock=FixedClock(STEP_TIME),
    )


async def test_live_turns_are_written_and_read_back_in_order(store: CogneeStore) -> None:
    """Brief 4: one JSON line per turn, read back complete and in order."""
    service = make_service(store)
    for turn in SESSIONS[LIVE_SESSION_ID]["turns"]:
        assert isinstance(await service.record_session_turn(CUSTOMER_ID, LIVE_SESSION_ID, turn), Ok)
    match await service.read_session_turns(CUSTOMER_ID, LIVE_SESSION_ID, new_trace_id()):
        case Ok(value=turns):
            assert [turn.turn_ref for turn in turns] == [
                "SESSION-GINZA-LIVE-99#1",
                "SESSION-GINZA-LIVE-99#2",
            ]
            assert turns[0].catalog_records[0].sku == "AU2090T-1A"
        case Err(error=error):
            raise AssertionError(error)


async def test_a_live_session_never_reaches_the_graph(store: CogneeStore) -> None:
    """INV-4: the session cache holds the turns; the graph keeps only what was ingested."""
    before = await store.read_graph(CUSTOMER_ID)
    service = make_service(store)
    extra_turn = {**SESSIONS[LIVE_SESSION_ID]["turns"][0], "turn_ref": "SESSION-GINZA-LIVE-99#3"}
    await service.record_session_turn(CUSTOMER_ID, LIVE_SESSION_ID, extra_turn)
    after = await store.read_graph(CUSTOMER_ID)
    assert set(after.nodes) == set(before.nodes)
    assert after.edges == before.edges
    assert "AU2090T-1A" not in after.nodes
    assert "SESSION-GINZA-LIVE-99" not in after.nodes


async def test_another_customer_cannot_read_the_session_of_a_customer(store: CogneeStore) -> None:
    """INV-2: the key holds the customer ID, so another customer reads nothing."""
    await store.add_graph(OTHER_CUSTOMER_ID, build_graph(EVENTS_OF_OTHER, {}).nodes)
    service = make_service(store)
    assert await service.read_session_turns(
        OTHER_CUSTOMER_ID, LIVE_SESSION_ID, new_trace_id()
    ) == Ok(value=())
