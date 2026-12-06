"""query360 in READ mode: the whole result against the expected results (Q1 to Q6, INV-2)."""

import json

import pytest

from customer360.adapters.llm import DATA_END, DATA_START, TransportExhausted
from customer360.domain.query_plan import QueryPlan
from customer360.domain.result import Err, Ok
from customer360.domain.vocabulary import QueryIntent, QueryMode, SpanKind, Verdict
from customer360.retrieval.query_service import ModeNotSupported, QueryService
from customer360.sessions.session_turns import InvalidIdentifier
from support_expectations import load_invariant_call, load_query_expectation, result_failures
from support_query import (
    ANSWER_TEXT,
    FIRST_CUSTOMER_GRAPH,
    LIVE_SESSION_ID,
    OTHER_CUSTOMER_GRAPH,
    PLANS,
    make_query_service,
)

FIRST_CUSTOMER_ID = "CUST-JP-1042"
OTHER_CUSTOMER_ID = "CUST-JP-2077"


async def run_query(service: QueryService, query_id: str):  # noqa: ANN201  # result type is long
    expectation = load_query_expectation(query_id)
    outcome = await service.query360(
        str(expectation["customer_id"]),
        str(expectation["question"]),
        QueryMode(str(expectation["mode"])),
        None if expectation["active_session_id"] is None else str(expectation["active_session_id"]),
    )
    match outcome:
        case Ok(value=result):
            return result
        case Err(error=error):
            raise AssertionError(error)


@pytest.mark.parametrize("query_id", list(PLANS))
async def test_the_result_meets_every_expectation_of_the_query(query_id: str) -> None:
    """Q1 to Q6: nodes, claims, traits, session hit, guard and actions, from the YAML."""
    service, _, _ = await make_query_service(PLANS[query_id])
    result = await run_query(service, query_id)
    expect = load_query_expectation(query_id)["expect"]
    assert result_failures(result, expect) == []  # type: ignore[arg-type]  # YAML mapping


async def test_another_customer_sees_only_its_own_graph_and_ignores_foreign_ids() -> None:
    """INV-2 (read): no node, claim, trait or session of another customer."""
    plan = QueryPlan(
        intents=(QueryIntent.ORDER_LIFECYCLE, QueryIntent.PRESCRIPTIONS),
        mentioned_ids=("ORD-5002", "RFD-882"),
        product_words=("John", "Dillinger", "Aviator"),
    )
    graphs = {FIRST_CUSTOMER_ID: FIRST_CUSTOMER_GRAPH, OTHER_CUSTOMER_ID: OTHER_CUSTOMER_GRAPH}
    service, _, _ = await make_query_service(plan, graphs)
    call = load_invariant_call("INV-2", 0)
    outcome = await service.query360(
        str(call["customer_id"]), str(call["question"]), QueryMode.READ, None
    )
    assert isinstance(outcome, Ok)
    assert result_failures(outcome.value, call["expect"]) == []  # type: ignore[arg-type]  # YAML


async def test_the_session_of_another_customer_is_not_read() -> None:
    """INV-4: the session key holds the customer, so another customer gets no session hit."""
    graphs = {FIRST_CUSTOMER_ID: FIRST_CUSTOMER_GRAPH, OTHER_CUSTOMER_ID: OTHER_CUSTOMER_GRAPH}
    service, _, _ = await make_query_service(PLANS["Q6"], graphs)
    outcome = await service.query360(OTHER_CUSTOMER_ID, "Advise.", QueryMode.READ, LIVE_SESSION_ID)
    assert isinstance(outcome, Ok)
    assert outcome.value.session_memory_hit is False
    assert "AU2090T-1A" not in outcome.value.nodes_visited


async def test_the_answer_is_written_from_the_claims_and_the_traits_only() -> None:
    """Plan D-17: the answer LLM never sees a record text."""
    service, transport, _ = await make_query_service(PLANS["Q1"])
    result = await run_query(service, "Q1")
    assert result.answer == ANSWER_TEXT
    answer_messages = transport.messages_by_purpose["answer"]
    evidence = json.loads(
        answer_messages[1].content.removeprefix(DATA_START).removesuffix(DATA_END)
    )
    assert {"question", "claims", "traits"} == set(evidence)
    assert any(claim["predicate"] == "refund_state" for claim in evidence["claims"])
    assert "Owndays" not in answer_messages[1].content


async def test_the_result_holds_telemetry_the_read_guard_and_business_ids_only() -> None:
    """Brief 5.4: READ mode has no actions and an ALLOW guard that used no model."""
    service, _, _ = await make_query_service(PLANS["Q1"])
    result = await run_query(service, "Q1")
    assert result.guard.verdict == Verdict.ALLOW
    assert result.guard.guard_model_used is None
    assert result.guard.rationale == "Read-only status lookup."
    assert (result.telemetry.answer_llm_calls, result.telemetry.parse_llm_calls) == (1, 1)
    assert result.telemetry.guard_llm_calls == 0
    assert result.telemetry.tokens_used == 240
    assert result.telemetry.models_routed == (
        "model-for-answer",
        "model-for-planner",
    )
    assert result.trace_id.startswith("trc_")
    assert all(edge.relation.value.isupper() for edge in result.edges_traversed)


async def test_one_trace_id_covers_the_planner_the_retrieval_and_the_answer() -> None:
    """Brief 6.6: the spans of one query share a trace ID, with the kinds that INV-7 needs."""
    service, _, spans = await make_query_service(PLANS["Q6"])
    expectation = load_query_expectation("Q6")
    outcome = await service.query360(
        FIRST_CUSTOMER_ID, str(expectation["question"]), QueryMode.READ, LIVE_SESSION_ID
    )
    assert isinstance(outcome, Ok)
    trace_spans = [span for span in spans if span.trace_id == outcome.value.trace_id]
    assert {span.name for span in trace_spans} == {
        SpanKind.LLM_PARSE,
        SpanKind.SESSION_READ,
        SpanKind.RETRIEVAL,
        SpanKind.LLM_ANSWER,
    }


async def test_the_execute_mode_is_not_available_yet() -> None:
    """P6 adds the action path. Until then the mode is refused, with no LLM call."""
    service, transport, _ = await make_query_service(PLANS["Q1"])
    outcome = await service.query360(FIRST_CUSTOMER_ID, "Order it.", QueryMode.EXECUTE_ACTION, None)
    assert outcome == Err(error=ModeNotSupported())
    assert transport.messages_by_purpose == {}


async def test_an_id_with_personal_data_is_refused_before_anything_is_read() -> None:
    """CLAUDE.md section 6: caller IDs reach keys and spans."""
    service, transport, _ = await make_query_service(PLANS["Q1"])
    outcome = await service.query360("090-1234-5678", "Status?", QueryMode.READ, None)
    assert outcome == Err(error=InvalidIdentifier())
    assert transport.messages_by_purpose == {}


async def test_a_failed_planner_call_is_an_error_and_nothing_is_answered() -> None:
    """Plan D-12: fail closed. No claim and no answer when the planner cannot be reached."""
    service, transport, _ = await make_query_service(PLANS["Q1"], llm_failures_first=4)
    outcome = await service.query360(FIRST_CUSTOMER_ID, "Status?", QueryMode.READ, None)
    assert outcome == Err(error=TransportExhausted(attempts=4))
    assert "answer" not in transport.messages_by_purpose
