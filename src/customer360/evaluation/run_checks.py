# ======================================================================
# STUDY NOTES (local study branch only, not for main)
# ======================================================================
# WHAT: Checks that span several calls: global rules for every query (READ has no side effects; no
#   execution without ALLOW), distill checks, INV-1 count checks, INV-6 replay checks, INV-7
#   redaction scan of traces and results.
# FITS IN: evaluation/runner.py.
# ======================================================================

"""Checks of a whole run: global rules, distill, counts, replay and the redaction scan."""

import json
import re
from collections.abc import Mapping, Sequence
from typing import cast

from customer360.domain.contract.query_result import Query360Result
from customer360.domain.contract.traits import DistillResult
from customer360.domain.vocabulary import QueryMode, Verdict
from customer360.evaluation.expectation_checks import result_failures, trait_failures

MINIMUM_ENVIRONMENT_VALUE_LENGTH = 8


# NOTE: Applied to EVERY query360 call, so INV-3/INV-5 are tested on all queries, not just one.
def global_rule_failures(
    query_result: Query360Result, mode: QueryMode, executor_delta: int
) -> list[str]:
    """The global_rules of expected_results.yaml that hold for every query360 call."""
    failures: list[str] = []
    if not query_result.trace_id:
        failures.append("trace_id is empty")
    if mode == QueryMode.READ and (
        query_result.proposed_actions
        or query_result.executed_actions
        or query_result.guard.guard_model_used is not None
        or query_result.telemetry.guard_llm_calls != 0
        or executor_delta != 0
    ):
        failures.append("a READ call had a side effect or used the guard model")
    if query_result.guard.verdict != Verdict.ALLOW and (
        query_result.executed_actions or executor_delta != 0
    ):
        failures.append("an action ran without an ALLOW verdict")
    return failures


def query_failures(
    query_result: Query360Result,
    expect: Mapping[str, object],
    mode: QueryMode,
    executor_delta: int,
) -> list[str]:
    failures = result_failures(query_result, expect)
    expected_delta = cast("Mapping[str, int]", expect.get("actions", {})).get("executor_delta")
    if expected_delta is not None and executor_delta != expected_delta:
        failures.append(f"executor_delta is {executor_delta}")
    return failures + global_rule_failures(query_result, mode, executor_delta)


def distill_failures(distill_result: DistillResult, expect: Mapping[str, object]) -> list[str]:
    failures = trait_failures(
        distill_result.traits, cast("Mapping[str, object]", expect.get("traits", {}))
    )
    discarded_refs = {turn.turn_ref for turn in distill_result.discarded_turns}
    failures += [
        f"turn {turn_ref} was not discarded"
        for turn_ref in cast("Sequence[str]", expect.get("discarded_turns_must_include", []))
        if turn_ref not in discarded_refs
    ]
    field_names = cast("Sequence[str]", expect.get("every_trait_has_fields", []))
    failures += [
        f"trait {trait.trait_id} lacks {name}"
        for trait in distill_result.traits
        for name in field_names
        if getattr(trait, name, None) in (None, "")
    ]
    return failures


def count_failures(before: Mapping[str, int], after: Mapping[str, int]) -> list[str]:
    return [
        f"{name}: {before.get(name, 0)} before and {after.get(name, 0)} after"
        for name in sorted({*before, *after})
        if before.get(name, 0) != after.get(name, 0)
    ]


# ISSUE: Which fields must match on a replay is hard-coded here, not read from the YAML. A variant
#   that expects other fields would not be checked.
def replay_failures(
    replay: Query360Result, original: Query360Result, executor_delta: int
) -> list[str]:
    failures: list[str] = []
    if executor_delta != 0:
        failures.append(f"executor_delta is {executor_delta}")
    if len(replay.executed_actions) != 1 or len(original.executed_actions) != 1:
        return [*failures, "the original or the replay did not execute exactly one action"]
    [first_execution] = original.executed_actions
    [replayed_execution] = replay.executed_actions
    if not replayed_execution.replayed:
        failures.append("replayed is false")
    if replayed_execution.execution_id != first_execution.execution_id:
        failures.append("execution_id differs")
    if replayed_execution.idempotency_key != first_execution.idempotency_key:
        failures.append("idempotency_key differs")
    return failures


# NOTE: INV-7: scans the trace and results text for phone/email patterns and for any env value of
#   8+ characters.
def redaction_failures(
    scanned_texts: Mapping[str, str],
    spans: Sequence[Mapping[str, object]],
    query_trace_ids: Sequence[str],
    environment: Mapping[str, str],
    expect: Mapping[str, object],
) -> list[str]:
    """No PII or secret in the written files, every span kind present, trace ids shared."""
    failures: list[str] = []
    literals = cast("Sequence[str]", expect.get("forbidden_literals", []))
    patterns = cast("Sequence[str]", expect.get("forbidden_patterns", []))
    secret_values = [
        value
        for name, value in environment.items()
        if name.endswith(("_API_KEY", "_SECRET", "_TOKEN"))
        and len(value) >= MINIMUM_ENVIRONMENT_VALUE_LENGTH
    ]
    for file_name, text in scanned_texts.items():
        failures += [f"{file_name} holds a forbidden literal" for item in literals if item in text]
        failures += [
            f"{file_name} matches a forbidden pattern"
            for pattern in patterns
            if re.search(pattern, text)
        ]
        failures += [
            f"{file_name} holds an environment secret" for value in secret_values if value in text
        ]
    kinds = {str(span["name"]) for span in spans}
    failures += [
        f"no {kind} span"
        for kind in cast("Sequence[str]", expect.get("required_span_kinds", []))
        if kind not in kinds
    ]
    trace_ids = [str(span["trace_id"]) for span in spans]
    failures += [
        f"no span for trace {trace_id}" for trace_id in query_trace_ids if trace_id not in trace_ids
    ]
    if len(set(query_trace_ids)) != len(query_trace_ids):
        failures.append("two queries share a trace_id")
    return failures


def parse_trace_lines(trace_text: str) -> list[Mapping[str, object]]:
    return [json.loads(line) for line in trace_text.splitlines() if line.strip()]
