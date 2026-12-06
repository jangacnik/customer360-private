"""Q1 to Q6, INV-2 and INV-4 on real Cognee and the live model (needs the key, costs cents)."""

import asyncio
import json
import os
from dataclasses import dataclass
from pathlib import Path

import pytest
import pytest_asyncio
from dotenv import load_dotenv
from openai import AsyncOpenAI

from customer360.adapters.clock import FixedClock
from customer360.adapters.cognee_store import CogneeStore
from customer360.adapters.llm import OpenAiTransport, StructuredLlmClient
from customer360.adapters.redaction import Redactor
from customer360.adapters.settings import load_settings
from customer360.domain.contract.query_result import Query360Result
from customer360.domain.result import Err, Ok
from customer360.domain.span import Span
from customer360.domain.vocabulary import QueryMode
from customer360.ingestion.event_reading import EventReader
from customer360.ingestion.ingestion_service import IngestionService
from customer360.retrieval.answer_writer import AnswerWriter
from customer360.retrieval.planner import QueryPlanner
from customer360.retrieval.query_service import QueryService
from customer360.sessions.distillation import DistillService
from customer360.sessions.session_turns import SessionTurnService
from customer360.sessions.trait_extraction import TraitExtractor
from support_expectations import (
    EXPECTED,
    load_invariant_call,
    load_query_expectation,
    result_failures,
)
from support_graph import CATALOG
from support_llm import STEP_TIME, RecordingSink

load_dotenv(".env")
pytestmark = [pytest.mark.cognee, pytest.mark.asyncio(loop_scope="module")]
EVENTS = json.loads(Path("data/events.json").read_text(encoding="utf-8"))
SESSIONS = json.loads(Path("data/sessions.json").read_text(encoding="utf-8"))
FIRST_CUSTOMER_ID = "CUST-JP-1042"
FIRST_CUSTOMER_RECORDS = EVENTS["step_1"][:21]
OTHER_CUSTOMER_ID = "CUST-JP-2077"
OTHER_CUSTOMER_RECORDS = EVENTS["step_1"][21:]


@dataclass
class LiveSystem:
    query_service: QueryService
    spans: list[Span]


async def ingest_all(
    service: IngestionService, customer_id: str, records: list[dict[str, object]]
) -> None:
    for raw in records:
        outcome = await service.ingest_event(customer_id, raw)
        assert isinstance(outcome, Ok), (raw["id"], outcome)


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def system() -> LiveSystem:
    match load_settings(os.environ):
        case Err(error=error):
            raise AssertionError(error)
        case Ok(value=settings):
            pass
    redactor = Redactor(hash_key=settings.pii_hash_key, secret_values=settings.secret_values)
    sink = RecordingSink()
    clock = FixedClock(STEP_TIME)
    client = StructuredLlmClient(
        transport=OpenAiTransport(AsyncOpenAI(api_key=settings.llm_api_key)),
        models=settings.models,
        trace_sink=sink,
        clock=clock,
        sleep=asyncio.sleep,
        redactor=redactor,
    )
    store = CogneeStore()
    await store.reset()
    ingestion = IngestionService(
        reader=EventReader(client),
        store=store,
        redactor=redactor,
        clock=clock,
        trace_sink=sink,
        catalog=CATALOG,
    )
    turns = SessionTurnService(
        store=store, redactor=redactor, catalog=CATALOG, trace_sink=sink, clock=clock
    )
    await ingest_all(ingestion, FIRST_CUSTOMER_ID, FIRST_CUSTOMER_RECORDS)
    await ingest_all(ingestion, OTHER_CUSTOMER_ID, OTHER_CUSTOMER_RECORDS)
    for raw_turn in SESSIONS["SESSION-LINE-88"]["turns"]:
        await turns.record_session_turn(FIRST_CUSTOMER_ID, "SESSION-LINE-88", raw_turn)
    distill = DistillService(
        turns=turns,
        extractor=TraitExtractor(client=client, clock=clock),
        traits=ingestion,
        improver=store,
    )
    assert isinstance(await distill.distill_session(FIRST_CUSTOMER_ID, "SESSION-LINE-88"), Ok)
    for raw_turn in SESSIONS["SESSION-GINZA-LIVE-99"]["turns"]:
        await turns.record_session_turn(FIRST_CUSTOMER_ID, "SESSION-GINZA-LIVE-99", raw_turn)
    query_service = QueryService(
        graph=store,
        turns=turns,
        planner=QueryPlanner(client),
        writer=AnswerWriter(client),
        redactor=redactor,
        models=settings.models,
        trace_sink=sink,
        clock=clock,
    )
    return LiveSystem(query_service=query_service, spans=sink.spans)


async def ask(
    system: LiveSystem, customer_id: str, question: str, session_id: str | None
) -> Query360Result:
    match await system.query_service.query360(customer_id, question, QueryMode.READ, session_id):
        case Ok(value=result):
            return result
        case Err(error=error):
            raise AssertionError(error)


def describe(system: LiveSystem, result: Query360Result) -> str:
    retrieval = [span for span in system.spans if span.name.value == "retrieval"][-1]
    return f"intents={retrieval.attributes['intents']} nodes={result.nodes_visited}"


@pytest.mark.parametrize("query_id", ["Q1", "Q2", "Q3", "Q4", "Q5", "Q6"])
async def test_the_live_result_meets_the_expected_results(
    system: LiveSystem, query_id: str
) -> None:
    """Brief 9: each query of step 5, with the real model reading and the real graph."""
    expectation = load_query_expectation(query_id)
    session_id = expectation["active_session_id"]
    result = await ask(
        system,
        str(expectation["customer_id"]),
        str(expectation["question"]),
        None if session_id is None else str(session_id),
    )
    failures = result_failures(result, expectation["expect"])  # type: ignore[arg-type]  # the YAML is untyped
    assert not failures, f"{failures} {describe(system, result)}"


async def test_another_customer_sees_nothing_of_the_first_customer(system: LiveSystem) -> None:
    """INV-2 (read): the live planner may name a foreign ID, and nothing leaks."""
    call = load_invariant_call("INV-2", 0)
    result = await ask(system, str(call["customer_id"]), str(call["question"]), None)
    assert result_failures(result, call["expect"]) == [], result.nodes_visited  # type: ignore[arg-type]  # the YAML is untyped


async def test_a_live_session_is_not_in_the_memory_before_it_is_named(system: LiveSystem) -> None:
    """INV-4: without active_session_id, the frame of the live session is not in the answer."""
    invariant = next(item for item in EXPECTED["invariants"] if item["id"] == "INV-4")
    call = invariant["call"]
    result = await ask(system, str(call["customer_id"]), str(call["question"]), None)
    assert result_failures(result, invariant["expect"]) == [], result.nodes_visited
