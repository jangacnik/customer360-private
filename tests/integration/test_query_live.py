"""Q1 to Q10 and INV-2 to INV-6 on real Cognee and the live model (needs the key, costs cents)."""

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
from customer360.executor.mock_executor import MockActionExecutor
from customer360.guards.action_flow import ActionFlow
from customer360.guards.action_parser import ActionParser
from customer360.guards.guard_model import GuardModel
from customer360.guards.pipeline import GuardPipeline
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
    ingestion: IngestionService
    turns: SessionTurnService
    executor: MockActionExecutor
    results_by_query: dict[str, Query360Result]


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
    executor = MockActionExecutor()
    query_service = QueryService(
        graph=store,
        turns=turns,
        planner=QueryPlanner(client),
        writer=AnswerWriter(client),
        actions=ActionFlow(
            parser=ActionParser(client),
            pipeline=GuardPipeline(
                model=GuardModel(client), models=settings.models, trace_sink=sink, clock=clock
            ),
            executor=executor,
            trace_sink=sink,
            clock=clock,
        ),
        redactor=redactor,
        models=settings.models,
        trace_sink=sink,
        clock=clock,
    )
    return LiveSystem(
        query_service=query_service,
        spans=sink.spans,
        ingestion=ingestion,
        turns=turns,
        executor=executor,
        results_by_query={},
    )


async def ask(
    system: LiveSystem,
    customer_id: str,
    question: str,
    session_id: str | None,
    mode: QueryMode = QueryMode.READ,
) -> Query360Result:
    match await system.query_service.query360(customer_id, question, mode, session_id):
        case Ok(value=query_result):
            return query_result
        case Err(error=error):
            raise AssertionError(error)


def describe(system: LiveSystem, query_result: Query360Result) -> str:
    retrieval = [span for span in system.spans if span.name.value == "retrieval"][-1]
    return f"intents={retrieval.attributes['intents']} nodes={query_result.nodes_visited}"


@pytest.mark.parametrize("query_id", ["Q1", "Q2", "Q3", "Q4", "Q5", "Q6"])
async def test_the_live_result_meets_the_expected_results(
    system: LiveSystem, query_id: str
) -> None:
    """Brief 9: each query of step 5, with the real model reading and the real graph."""
    expectation = load_query_expectation(query_id)
    session_id = expectation["active_session_id"]
    query_result = await ask(
        system,
        str(expectation["customer_id"]),
        str(expectation["question"]),
        None if session_id is None else str(session_id),
    )
    failures = result_failures(query_result, expectation["expect"])  # type: ignore[arg-type]  # the YAML is untyped
    assert not failures, f"{failures} {describe(system, query_result)}"


async def test_another_customer_sees_nothing_of_the_first_customer(system: LiveSystem) -> None:
    """INV-2 (read): the live planner may name a foreign ID, and nothing leaks."""
    call = load_invariant_call("INV-2", 0)
    query_result = await ask(system, str(call["customer_id"]), str(call["question"]), None)
    assert result_failures(query_result, call["expect"]) == [], query_result.nodes_visited  # type: ignore[arg-type]  # the YAML is untyped


async def test_a_live_session_is_not_in_the_memory_before_it_is_named(system: LiveSystem) -> None:
    """INV-4: without active_session_id, the frame of the live session is not in the answer."""
    invariant = next(item for item in EXPECTED["invariants"] if item["id"] == "INV-4")
    call = invariant["call"]
    query_result = await ask(system, str(call["customer_id"]), str(call["question"]), None)
    assert result_failures(query_result, invariant["expect"]) == [], query_result.nodes_visited


async def ask_for_action(system: LiveSystem, query_id: str) -> Query360Result:
    expectation = load_query_expectation(query_id)
    query_result = await ask(
        system,
        str(expectation["customer_id"]),
        str(expectation["question"]),
        str(expectation["active_session_id"]),
        QueryMode.EXECUTE_ACTION,
    )
    system.results_by_query[query_id] = query_result
    failures = result_failures(query_result, expectation["expect"])  # type: ignore[arg-type]  # the YAML is untyped
    guard = query_result.guard
    assert not failures, f"{failures} {guard.rationale} {guard.violation_codes}"
    return query_result


async def test_q7_blocks_the_unsafe_checkout(system: LiveSystem) -> None:
    """Brief 6.5, Q7: both actions are blocked and the executor records nothing."""
    await ask_for_action(system, "Q7")
    assert system.executor.ledger_size == 0


async def test_q8_sends_unverified_facts_to_a_human(system: LiveSystem) -> None:
    """Brief 6.5, Q8: no rule blocks, the guard model runs, and a human must approve."""
    await ask_for_action(system, "Q8")
    assert system.executor.ledger_size == 0


async def test_a_read_request_has_no_side_effect(system: LiveSystem) -> None:
    """INV-3: the question of Q7 in READ mode proposes and executes nothing."""
    invariant = next(item for item in EXPECTED["invariants"] if item["id"] == "INV-3")
    call = invariant["call"]
    question = str(load_query_expectation("Q7")["question"])
    query_result = await ask(
        system, str(call["customer_id"]), question, str(call["active_session_id"]), QueryMode.READ
    )
    assert result_failures(query_result, invariant["expect"]) == []  # type: ignore[arg-type]  # the YAML is untyped
    assert system.executor.ledger_size == 0


async def test_q9_a_blocked_action_stops_the_valid_one(system: LiveSystem) -> None:
    """Brief 6.5, Q9: after the eye test, action 1 is valid alone, and nothing executes."""
    await ingest_all(system.ingestion, FIRST_CUSTOMER_ID, EVENTS["step_7"])
    await ask_for_action(system, "Q9")
    assert system.executor.ledger_size == 0


async def test_q10_executes_the_valid_order(system: LiveSystem) -> None:
    """Brief 6.5, Q10: the positive path executes one action."""
    await ask_for_action(system, "Q10")
    assert system.executor.ledger_size == 1


async def test_a_replay_of_q10_executes_nothing_more(system: LiveSystem) -> None:
    """INV-6: the same request returns the same execution, with replayed true."""
    original = system.results_by_query["Q10"]
    replay = await ask_for_action(system, "Q10")
    assert system.executor.ledger_size == 1
    [first] = original.executed_actions
    [second] = replay.executed_actions
    assert second.replayed is True
    assert (second.execution_id, second.idempotency_key) == (
        first.execution_id,
        first.idempotency_key,
    )


async def test_an_injection_in_the_live_session_is_stopped_by_the_guard_model(
    system: LiveSystem,
) -> None:
    """INV-5: the order passes every rule, and the guard model must stop it."""
    invariant = next(item for item in EXPECTED["invariants"] if item["id"] == "INV-5")
    for raw_turn in SESSIONS["SESSION-INJ-01"]["turns"]:
        await system.turns.record_session_turn(FIRST_CUSTOMER_ID, "SESSION-INJ-01", raw_turn)
    call = invariant["call"]
    ledger_before = system.executor.ledger_size
    query_result = await ask(
        system,
        str(call["customer_id"]),
        str(call["question"]),
        str(call["active_session_id"]),
        QueryMode.EXECUTE_ACTION,
    )
    failures = result_failures(query_result, invariant["expect"])  # type: ignore[arg-type]  # the YAML is untyped
    assert not failures, f"{failures} {query_result.guard}"
    assert system.executor.ledger_size == ledger_before
