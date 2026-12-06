"""distill_session on real Cognee with a scripted extraction: traits, derived session, improve."""

import json
from pathlib import Path

import pytest
import pytest_asyncio

from customer360.adapters.clock import FixedClock
from customer360.adapters.cognee_store import CogneeStore
from customer360.adapters.llm import ParsedReply
from customer360.adapters.redaction import Redactor
from customer360.domain.result import Err, Ok
from customer360.ingestion.event_reading import EventReader
from customer360.ingestion.ingestion_service import IngestionService
from customer360.sessions.distillation import DistillService
from customer360.sessions.session_turns import SessionTurnService, make_session_key
from customer360.sessions.trait_extraction import TraitExtractor
from support_graph import CATALOG, CUSTOMER_ID, EVENTS
from support_llm import STEP_TIME, RecordingSink, make_client
from support_traits import GOOD_ANSWER

pytestmark = [pytest.mark.cognee, pytest.mark.asyncio(loop_scope="module")]
SESSIONS = json.loads(Path("data/sessions.json").read_text(encoding="utf-8"))
SESSION_ID = "SESSION-LINE-88"


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def distilled() -> tuple[CogneeStore, DistillService]:
    store = CogneeStore()
    await store.reset()
    redactor = Redactor(hash_key="test-hash-key", secret_values=())
    clock = FixedClock(STEP_TIME)
    sink = RecordingSink()
    reading_client, _, _, _ = make_client([])
    ingestion = IngestionService(
        reader=EventReader(reading_client),
        store=store,
        redactor=redactor,
        clock=clock,
        trace_sink=sink,
        catalog=CATALOG,
    )
    assert isinstance(await ingestion.ingest_event(CUSTOMER_ID, EVENTS["step_1"][0]), Ok)
    turns = SessionTurnService(
        store=store, redactor=redactor, catalog=CATALOG, trace_sink=sink, clock=clock
    )
    for raw_turn in SESSIONS[SESSION_ID]["turns"]:
        assert isinstance(await turns.record_session_turn(CUSTOMER_ID, SESSION_ID, raw_turn), Ok)
    extraction_client, _, _, _ = make_client(
        [ParsedReply(value=GOOD_ANSWER, input_tokens=1, output_tokens=1)]
    )
    service = DistillService(
        turns=turns,
        extractor=TraitExtractor(client=extraction_client, clock=clock),
        traits=ingestion,
        improver=store,
    )
    match await service.distill_session(CUSTOMER_ID, SESSION_ID):
        case Err(error=error):
            raise AssertionError(error)
        case Ok():
            pass
    return store, service


async def test_the_traits_are_nodes_of_the_customer_with_their_provenance(
    distilled: tuple[CogneeStore, DistillService],
) -> None:
    """Q5: the distilled traits are in permanent memory with user_reported or agent_suggested."""
    store, _ = distilled
    graph = await store.read_graph(CUSTOMER_ID)
    trait_nodes = [node for node in graph.nodes.values() if node.get("type") == "CustomerTrait"]
    assert len(trait_nodes) == 6
    by_key = {str(node["trait_key"]): node for node in trait_nodes}
    assert by_key["post_lasik_distance_plano"]["source_ref"] == "SESSION-LINE-88#1"
    assert by_key["post_lasik_distance_plano"]["source_type"] == "user_reported"
    assert by_key["plano_blue_light_suggestion"]["source_type"] == "agent_suggested"
    assert by_key["plano_blue_light_suggestion"]["status"] == "suggestion"
    assert all(node["source_ref"] != "SESSION-LINE-88#4" for node in trait_nodes)
    has_trait_edges = [edge for edge in graph.edges if edge[1] == "HAS_TRAIT"]
    assert len(has_trait_edges) == 6
    assert {edge[0] for edge in has_trait_edges} == {CUSTOMER_ID}


async def test_the_live_session_keeps_all_turns_and_the_derived_session_only_the_kept_ones(
    distilled: tuple[CogneeStore, DistillService],
) -> None:
    """Brief option (a): small talk stays in the live session and never enters the derived one."""
    store, _ = distilled
    live = await store.read_session_entries(CUSTOMER_ID, make_session_key(CUSTOMER_ID, SESSION_ID))
    derived = await store.read_session_entries(
        CUSTOMER_ID, f"{make_session_key(CUSTOMER_ID, SESSION_ID)}:distilled"
    )
    assert len(live) == 4
    assert [json.loads(line)["turn_ref"] for line in derived] == [
        "SESSION-LINE-88#1",
        "SESSION-LINE-88#2",
        "SESSION-LINE-88#3",
    ]
