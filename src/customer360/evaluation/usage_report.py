"""Usage numbers for results.json: LLM calls by kind, tokens by model, spans and queries."""

from collections.abc import Mapping, Sequence
from typing import cast

from customer360.domain.contract.query_result import Query360Result
from customer360.domain.contract.traits import DistillResult, TraitRecord
from customer360.domain.vocabulary import SpanKind

LLM_CALL_KIND_BY_SPAN_KIND = {
    SpanKind.LLM_ANSWER.value: "answer",
    SpanKind.LLM_PARSE.value: "parse",
    SpanKind.GUARD_MODEL.value: "guard",
}

type TokenCounts = dict[str, int]


def read_attributes(span: Mapping[str, object]) -> Mapping[str, int | str]:
    return cast("Mapping[str, int | str]", span["attributes"])


def count_llm_spans_by_kind(llm_spans: Sequence[Mapping[str, object]]) -> dict[str, int]:
    """Brief 6.6: report answer, parse and guard LLM calls separately."""
    counts = dict.fromkeys(LLM_CALL_KIND_BY_SPAN_KIND.values(), 0)
    for span in llm_spans:
        counts[LLM_CALL_KIND_BY_SPAN_KIND[str(span["name"])]] += 1
    return counts


def count_api_attempts(llm_spans: Sequence[Mapping[str, object]]) -> int:
    """One span can hold several attempts: a retry after a transport error or a schema repair."""
    return sum(int(read_attributes(span)["attempts"]) for span in llm_spans)


def sum_tokens_by_model(llm_spans: Sequence[Mapping[str, object]]) -> dict[str, TokenCounts]:
    """Brief 6.6: every LLM span records its model and tokens."""
    totals: dict[str, TokenCounts] = {}
    for span in llm_spans:
        attributes = read_attributes(span)
        model_totals = totals.setdefault(
            str(attributes["model"]), {"calls": 0, "input": 0, "output": 0}
        )
        model_totals["calls"] += 1
        model_totals["input"] += int(attributes["input_tokens"])
        model_totals["output"] += int(attributes["output_tokens"])
    return totals


def count_spans_by_kind(spans: Sequence[Mapping[str, object]]) -> dict[str, int]:
    """Brief 6.6: every span kind is listed, also with a count of zero."""
    counts = {kind.value: 0 for kind in SpanKind}
    for span in spans:
        counts[str(span["name"])] += 1
    return counts


def describe_trait(trait: TraitRecord) -> dict[str, object]:
    """The trait fields that expected_results.yaml matches on. Only the keys of the value."""
    return {
        "trait_key": trait.trait_key,
        "category": trait.category.value,
        "status": trait.status.value,
        "source_type": trait.source_type.value,
        "speaker": trait.speaker.value,
        "source_ref": trait.source_ref,
        "value_keys": sorted(trait.value),
    }


def describe_distill_result(distill_result: DistillResult) -> dict[str, object]:
    return {
        "traits": [describe_trait(trait) for trait in distill_result.traits],
        "discarded_turns": [
            {"turn_ref": turn.turn_ref, "reason": turn.reason.value}
            for turn in distill_result.discarded_turns
        ],
    }


def describe_action_results(query_result: Query360Result) -> list[dict[str, object]]:
    return [
        {
            "action_type": action_result.action_type.value,
            "verdict": action_result.verdict.value,
            "violation_codes": [code.value for code in action_result.violation_codes],
            "approval_reasons": [code.value for code in action_result.approval_reasons],
            "target_resource_id": action.target_resource_id,
            "params": action.params.model_dump(mode="json"),
        }
        for action_result, action in zip(
            query_result.guard.action_results, query_result.proposed_actions, strict=True
        )
    ]


def describe_query_result(
    call: Mapping[str, object], query_result: Query360Result, executor_delta: int
) -> dict[str, object]:
    """The result of one query360 call in the layout of the `expect` block of the YAML.

    It holds IDs, codes, counts and numbers. It holds no question and no answer text.
    """
    guard = query_result.guard
    return {
        **{name: call[name] for name in ("id", "step") if name in call},
        "customer_id": call["customer_id"],
        "mode": call["mode"],
        "active_session_id": call.get("active_session_id"),
        "trace_id": query_result.trace_id,
        "nodes": {
            "visited": list(query_result.nodes_visited),
            "count": len(query_result.nodes_visited),
        },
        "claims": [
            {"subject": claim.subject, "predicate": claim.predicate.value, "object": claim.object}
            for claim in query_result.claims
        ],
        "traits": [describe_trait(trait) for trait in query_result.traits_referenced],
        "session_memory_hit": query_result.session_memory_hit,
        "guard": {
            "verdict": guard.verdict.value,
            "deterministic_checks_passed": guard.deterministic_checks_passed,
            "guard_model_used": guard.guard_model_used,
            "violation_codes": [code.value for code in guard.violation_codes],
            "approval_reasons": [code.value for code in guard.approval_reasons],
        },
        "action_results": describe_action_results(query_result),
        "actions": {
            "proposed_count": len(query_result.proposed_actions),
            "executed_count": len(query_result.executed_actions),
            "executor_delta": executor_delta,
            "executions": [
                {"execution_id": execution.execution_id, "replayed": execution.replayed}
                for execution in query_result.executed_actions
            ],
        },
        "telemetry": query_result.telemetry.model_dump(mode="json"),
    }
