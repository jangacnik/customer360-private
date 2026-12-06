"""Run-level checks of the evaluation runner (brief 2, 6.6, 9)."""

from datetime import datetime

from customer360.domain.contract.actions import ExecutedAction
from customer360.domain.contract.query_result import Query360Result
from customer360.domain.vocabulary import QueryMode
from customer360.evaluation.run_checks import (
    count_failures,
    global_rule_failures,
    redaction_failures,
    replay_failures,
)
from customer360.evaluation.runner import count_graph, read_step_times
from support_query import (
    LIVE_SESSION_ID,
    PLANS,
    make_query_service,
)

EXPECTATION = {
    "forbidden_literals": ["lukas.weber@example.com"],
    "forbidden_patterns": [r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"],
    "required_span_kinds": ["retrieval", "executor"],
}


async def read_result() -> Query360Result:
    service, _, _ = await make_query_service(PLANS["Q1"])
    outcome = await service.query360("CUST-JP-1042", "Status?", QueryMode.READ, LIVE_SESSION_ID)
    assert outcome.__class__.__name__ == "Ok"
    return outcome.value  # type: ignore[union-attr]  # checked on the line before


async def test_a_clean_read_call_meets_the_global_rules() -> None:
    """expected_results.yaml global_rules: a READ call has no side effect."""
    query_result = await read_result()
    assert global_rule_failures(query_result, QueryMode.READ, 0) == []
    assert global_rule_failures(query_result, QueryMode.READ, 1) != []


async def test_a_replay_must_return_the_same_execution_with_replayed_true() -> None:
    """INV-6 shape: same execution id and key, replayed true, no ledger change."""
    query_result = await read_result()
    first = ExecutedAction(
        action_id="ACT-1", idempotency_key="key", execution_id="EXE-1", replayed=False
    )
    original = query_result.model_copy(update={"executed_actions": (first,)})
    good = query_result.model_copy(
        update={"executed_actions": (first.model_copy(update={"replayed": True}),)}
    )
    assert replay_failures(good, original, 0) == []
    assert replay_failures(original, original, 0) == ["replayed is false"]
    assert replay_failures(good, original, 1) == ["executor_delta is 1"]


def test_counts_that_differ_are_reported_by_name() -> None:
    """INV-1 shape: counts by node type and edge type stay the same."""
    assert count_failures({"node:Order": 8}, {"node:Order": 8}) == []
    assert count_failures({"node:Order": 8}, {"node:Order": 9}) == [
        "node:Order: 8 before and 9 after"
    ]


def test_the_graph_is_counted_by_our_node_types_and_by_relation() -> None:
    nodes = {"A": {"type": "Order"}, "B": {"type": "Order"}, "C": {"type": "Other"}}
    assert count_graph(nodes, [("A", "REPLACED_BY", "B")]) == {
        "node:Order": 2,
        "edge:REPLACED_BY": 1,
    }


def test_the_step_times_come_from_the_clock_block() -> None:
    """Brief 3.2: keys such as steps_1_to_6 cover each step of the range."""
    times = read_step_times(
        {"steps_1_to_6": "2026-12-03T14:12:00+09:00", "step_9": "2026-12-03T14:45:00+09:00"}
    )
    assert times[6] == datetime.fromisoformat("2026-12-03T14:12:00+09:00")
    assert times[9] == datetime.fromisoformat("2026-12-03T14:45:00+09:00")
    assert 7 not in times


def test_the_redaction_scan_finds_a_literal_a_pattern_and_a_missing_span_kind() -> None:
    """Brief 6.6 and INV-7 shape."""
    spans = [{"name": "retrieval", "trace_id": "trc_a"}]
    failures = redaction_failures(
        {"trace": "mail lukas.weber@example.com"}, spans, ["trc_a", "trc_b"], {}, EXPECTATION
    )
    assert "trace holds a forbidden literal" in failures
    assert "trace matches a forbidden pattern" in failures
    assert "no executor span" in failures
    assert "no span for trace trc_b" in failures
    assert (
        redaction_failures({"trace": "clean"}, spans, ["trc_a"], {"X_API_KEY": "secret-value"}, {})
        == []
    )


def test_an_environment_secret_in_a_file_is_found() -> None:
    failures = redaction_failures(
        {"results": "token secret-value-1"}, [], [], {"X_API_KEY": "secret-value-1"}, {}
    )
    assert failures == ["results holds an environment secret"]


async def test_a_replay_check_fails_without_a_crash_when_the_original_did_not_execute() -> None:
    """A guard answer that blocks Q10 must fail one check, not stop the whole run."""
    query_result = await read_result()
    assert replay_failures(query_result, query_result, 0) == [
        "the original or the replay did not execute exactly one action"
    ]
