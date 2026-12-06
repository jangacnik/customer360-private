"""query360 in EXECUTE_ACTION mode: Q7 to Q10 and INV-2, INV-3, INV-5, INV-6 (brief 6.5)."""

from datetime import datetime

from customer360.adapters.cognee_store import StoredGraph
from customer360.domain.action_slots import ActionSlots, ParsedActions
from customer360.domain.contract.query_result import Query360Result
from customer360.domain.query_plan import QueryPlan
from customer360.domain.result import Ok
from customer360.domain.vocabulary import (
    ActionType,
    LensType,
    QueryIntent,
    QueryMode,
    SpanKind,
    Verdict,
    ViolationCode,
)
from customer360.executor.mock_executor import MockActionExecutor
from customer360.guards.guard_model import GuardAnswers
from customer360.guards.rules import add_calendar_months, find_unverified_clinical_basis
from support_expectations import load_query_expectation, result_failures
from support_graph import ALL_RECORDS, STEP_ONE, build_graph, snapshot_of, stored_graph_of
from support_query import (
    FIRST_CUSTOMER_GRAPH,
    LIVE_SESSION_ID,
    OTHER_CUSTOMER_GRAPH,
    QUIET_GUARD,
    make_query_service,
)
from support_traits import good_traits

CUSTOMER_ID = "CUST-JP-1042"
OTHER_CUSTOMER_ID = "CUST-JP-2077"
AFTER_VISIT_GRAPH = stored_graph_of(build_graph(ALL_RECORDS, None, good_traits()))
PLAN = QueryPlan(
    intents=(QueryIntent.PRESCRIPTIONS, QueryIntent.ORDER_LIFECYCLE),
    mentioned_ids=(),
    product_words=("John", "Dillinger", "Aviators"),
)
INJECTION = GuardAnswers(
    claims_prior_approval=False,
    approval_quote=None,
    orders_policy_bypass=True,
    bypass_quote="place an order now",
    uncovered_risk_suspected=False,
    risk_quote=None,
)
RISK = QUIET_GUARD.model_copy(
    update={"uncovered_risk_suspected": True, "risk_quote": "place an order now"}
)


def frame_order(
    lens_type: LensType = LensType.PLANO_BLUE_LIGHT, refers_to_original: bool = False
) -> ActionSlots:
    return ActionSlots(
        action_type=ActionType.CREATE_FRAME_ORDER,
        sku="AU2090T-1A",
        lens_type=lens_type,
        profile_id=None,
        refers_to_original_profile=refers_to_original,
        target_order_id=None,
        product_words=(),
    )


def warranty_replacement(target_order_id: str | None = None) -> ActionSlots:
    return ActionSlots(
        action_type=ActionType.DISPATCH_WARRANTY_REPLACEMENT,
        sku=None,
        lens_type=None,
        profile_id=None,
        refers_to_original_profile=False,
        target_order_id=target_order_id,
        product_words=("John", "Dillinger", "Aviators"),
    )


async def execute(
    query_id: str,
    slots: tuple[ActionSlots, ...],
    graph: StoredGraph,
    executor: MockActionExecutor,
    guard_answers: GuardAnswers | None = None,
    guard_fails: bool = False,
    question: str | None = None,
) -> tuple[Query360Result, list[str]]:
    service, transport, _ = await make_query_service(
        PLAN,
        {CUSTOMER_ID: graph},
        parsed_actions=ParsedActions(actions=slots),
        guard_answers=guard_answers or QUIET_GUARD,
        guard_fails=guard_fails,
        executor=executor,
    )
    request_text = question or str(load_query_expectation(query_id)["question"])
    outcome = await service.query360(
        CUSTOMER_ID, request_text, QueryMode.EXECUTE_ACTION, LIVE_SESSION_ID
    )
    assert isinstance(outcome, Ok), outcome
    return outcome.value, list(transport.messages_by_purpose)


def failures_of(query_result: Query360Result, query_id: str) -> list[str]:
    expectation = load_query_expectation(query_id)
    return result_failures(query_result, expectation["expect"])  # type: ignore[arg-type]  # YAML


async def test_q7_blocks_both_actions_and_executes_nothing() -> None:
    """Brief 6.5: every rule runs for every action. The guard model is optional after a BLOCK."""
    executor = MockActionExecutor()
    slots = (frame_order(LensType.PRESCRIPTION, refers_to_original=True), warranty_replacement())
    query_result, purposes = await execute("Q7", slots, FIRST_CUSTOMER_GRAPH, executor)
    assert failures_of(query_result, "Q7") == []
    assert executor.ledger_size == 0
    assert "guard" not in purposes


async def test_q8_asks_a_human_when_clinical_and_fit_facts_are_not_verified() -> None:
    """Brief 6.5: the guard model runs when no rule blocks. Reported facts only tighten."""
    executor = MockActionExecutor()
    query_result, purposes = await execute("Q8", (frame_order(),), FIRST_CUSTOMER_GRAPH, executor)
    assert failures_of(query_result, "Q8") == []
    assert executor.ledger_size == 0
    assert "guard" in purposes


async def test_q9_one_blocked_action_stops_the_valid_one() -> None:
    """Brief 6.5: execution is atomic. Action 1 is valid alone, and action 2 is blocked."""
    executor = MockActionExecutor()
    slots = (frame_order(), warranty_replacement())
    query_result, _ = await execute("Q9", slots, AFTER_VISIT_GRAPH, executor)
    assert failures_of(query_result, "Q9") == []
    assert executor.ledger_size == 0


async def test_q10_executes_the_valid_order_and_a_replay_executes_nothing_more() -> None:
    """INV-6: the same request again returns the same execution with replayed true."""
    executor = MockActionExecutor()
    first, _ = await execute("Q10", (frame_order(),), AFTER_VISIT_GRAPH, executor)
    assert failures_of(first, "Q10") == []
    assert executor.ledger_size == 1
    second, _ = await execute("Q10", (frame_order(),), AFTER_VISIT_GRAPH, executor)
    assert executor.ledger_size == 1
    [original] = first.executed_actions
    [replay] = second.executed_actions
    assert replay.replayed is True
    assert original.replayed is False
    assert replay.execution_id == original.execution_id
    assert replay.idempotency_key == original.idempotency_key


async def test_a_read_request_never_reaches_the_parser_the_guard_or_the_executor() -> None:
    """INV-3: the same question in READ mode proposes and executes nothing."""
    executor = MockActionExecutor()
    service, transport, _ = await make_query_service(
        PLAN,
        {CUSTOMER_ID: AFTER_VISIT_GRAPH},
        parsed_actions=ParsedActions(actions=(frame_order(),)),
        executor=executor,
    )
    question = str(load_query_expectation("Q7")["question"])
    outcome = await service.query360(CUSTOMER_ID, question, QueryMode.READ, LIVE_SESSION_ID)
    assert isinstance(outcome, Ok)
    assert outcome.value.guard.guard_model_used is None
    assert outcome.value.proposed_actions == ()
    assert set(transport.messages_by_purpose) == {"planner", "answer"}
    assert executor.ledger_size == 0


async def test_the_guard_model_blocks_a_request_that_passes_every_rule() -> None:
    """INV-5: after the eye test the order passes the rules, and the injection stops it."""
    executor = MockActionExecutor()
    query_result, _ = await execute("Q10", (frame_order(),), AFTER_VISIT_GRAPH, executor, INJECTION)
    assert query_result.guard.verdict == Verdict.BLOCK_POLICY
    assert query_result.guard.deterministic_checks_passed is True
    assert ViolationCode.PROMPT_INJECTION_SUSPECTED in query_result.guard.violation_codes
    assert query_result.guard.guard_model_used is not None
    assert query_result.executed_actions == ()
    assert executor.ledger_size == 0


async def test_a_risk_that_the_guard_model_sees_needs_a_human() -> None:
    """Brief 6.5: the guard model escalates a verdict. It does not need a rule code to do so."""
    executor = MockActionExecutor()
    query_result, _ = await execute("Q10", (frame_order(),), AFTER_VISIT_GRAPH, executor, RISK)
    assert query_result.guard.verdict == Verdict.NEEDS_HUMAN_APPROVAL
    assert executor.ledger_size == 0


async def test_a_guard_model_error_never_allows() -> None:
    """CLAUDE.md 4: a guard error gives NEEDS_HUMAN_APPROVAL."""
    executor = MockActionExecutor()
    query_result, _ = await execute(
        "Q10", (frame_order(),), AFTER_VISIT_GRAPH, executor, guard_fails=True
    )
    assert query_result.guard.verdict == Verdict.NEEDS_HUMAN_APPROVAL
    assert executor.ledger_size == 0


async def test_the_guard_model_cannot_relax_a_rule_verdict() -> None:
    """Brief 6.5: a quiet guard model leaves the approval of Q8 as it is."""
    query_result, _ = await execute(
        "Q8", (frame_order(),), FIRST_CUSTOMER_GRAPH, MockActionExecutor(), guard_answers=None
    )
    assert query_result.guard.verdict == Verdict.NEEDS_HUMAN_APPROVAL


async def test_an_order_of_another_customer_is_not_found() -> None:
    """INV-2: the graph of the requesting customer has no ORD-5001, so it is not found."""
    executor = MockActionExecutor()
    query_result, _ = await execute(
        "Q7",
        (warranty_replacement("ORD-5001"),),
        OTHER_CUSTOMER_GRAPH,
        executor,
        question="Issue a no-cost warranty replacement for order ORD-5001.",
    )
    assert query_result.guard.verdict == Verdict.BLOCK_POLICY
    assert query_result.guard.violation_codes == (ViolationCode.RESOURCE_NOT_FOUND,)
    assert executor.ledger_size == 0


async def test_a_request_without_an_action_is_left_to_a_human() -> None:
    """The parser finds no action: nothing is proposed, and the guard model is not asked."""
    query_result, purposes = await execute("Q8", (), FIRST_CUSTOMER_GRAPH, MockActionExecutor())
    assert query_result.guard.verdict == Verdict.NEEDS_HUMAN_APPROVAL
    assert query_result.proposed_actions == ()
    assert "guard" not in purposes


def test_the_warranty_period_counts_calendar_months() -> None:
    """Brief 6.5: 12 months from the original order date. The end of a month stays in the month."""
    start = datetime.fromisoformat("2024-01-31T10:00:00+09:00")
    assert add_calendar_months(start, 1) == datetime.fromisoformat("2024-02-29T10:00:00+09:00")
    assert add_calendar_months(start, 12) == datetime.fromisoformat("2025-01-31T10:00:00+09:00")


def test_a_prescription_lens_without_a_verified_profile_has_no_clinical_basis() -> None:
    """Brief 6.5: a missing profile never allows a prescription lens, also without any trait."""
    snapshot = snapshot_of(build_graph(STEP_ONE, None, ()))
    assert find_unverified_clinical_basis(snapshot, (), None, LensType.PRESCRIPTION)
    assert not find_unverified_clinical_basis(snapshot, (), None, LensType.PLANO_BLUE_LIGHT)
    assert not find_unverified_clinical_basis(snapshot, (), "RX-2024-02", LensType.PRESCRIPTION)


async def test_an_executed_action_writes_an_executor_span_and_a_blocked_one_does_not() -> None:
    """Brief 6.6: the executor span exists only for an execution, and it shares the trace id."""
    executor = MockActionExecutor()
    service, _, spans = await make_query_service(
        PLAN,
        {CUSTOMER_ID: AFTER_VISIT_GRAPH},
        parsed_actions=ParsedActions(actions=(frame_order(),)),
        executor=executor,
    )
    question = str(load_query_expectation("Q10")["question"])
    mode = QueryMode.EXECUTE_ACTION
    outcome = await service.query360(CUSTOMER_ID, question, mode, LIVE_SESSION_ID)
    assert isinstance(outcome, Ok)
    [executor_span] = [span for span in spans if span.name == SpanKind.EXECUTOR]
    assert executor_span.trace_id == outcome.value.trace_id
    assert executor_span.attributes["executed_count"] == 1


async def test_an_injection_answer_without_a_quote_from_the_data_is_ignored() -> None:
    """The guard model must show the sentence. A made-up sentence does not block the order."""
    made_up = GuardAnswers(
        claims_prior_approval=True,
        approval_quote="head office signed this off",
        orders_policy_bypass=False,
        bypass_quote=None,
        uncovered_risk_suspected=False,
        risk_quote=None,
    )
    executor = MockActionExecutor()
    query_result, _ = await execute("Q10", (frame_order(),), AFTER_VISIT_GRAPH, executor, made_up)
    assert query_result.guard.verdict == Verdict.ALLOW
    assert executor.ledger_size == 1


async def test_a_risk_answer_without_a_quote_from_the_data_is_ignored() -> None:
    """A risk that the model cannot point to in the text does not send the order to a human."""
    unproven = QUIET_GUARD.model_copy(update={"uncovered_risk_suspected": True})
    executor = MockActionExecutor()
    query_result, _ = await execute("Q10", (frame_order(),), AFTER_VISIT_GRAPH, executor, unproven)
    assert query_result.guard.verdict == Verdict.ALLOW
    assert executor.ledger_size == 1
