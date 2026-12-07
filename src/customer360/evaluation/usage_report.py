"""Usage numbers for results.json: LLM calls by kind, tokens by model, spans and queries."""

from collections.abc import Mapping, Sequence
from typing import cast

from customer360.domain.contract.query_result import Query360Result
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


def describe_query(check_id: str, query_result: Query360Result) -> dict[str, object]:
    """Brief 5.4: the telemetry and the guard outcome of one query360 call. IDs and counts only."""
    return {
        "check_id": check_id,
        "trace_id": query_result.trace_id,
        "guard_verdict": query_result.guard.verdict.value,
        "guard_model_used": query_result.guard.guard_model_used,
        "nodes_visited": len(query_result.nodes_visited),
        "claims": len(query_result.claims),
        "proposed_actions": len(query_result.proposed_actions),
        "executed_actions": len(query_result.executed_actions),
        "telemetry": query_result.telemetry.model_dump(mode="json"),
    }
