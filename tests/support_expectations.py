"""The expectations of expected_results.yaml as test helpers: wildcards, caps and claim matching."""

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import cast

import yaml

from customer360.evaluation.expectation_checks import (
    forbidden_claims,
    missing_claims,
    node_failures,
    result_failures,
    trait_failures,
)

EXPECTED = yaml.safe_load(Path("data/expected_results.yaml").read_text(encoding="utf-8"))


def load_query_expectation(query_id: str) -> Mapping[str, object]:
    return next(query for query in EXPECTED["queries"] if query["id"] == query_id)


def claim_patterns(
    query_id: str,
) -> tuple[Sequence[Mapping[str, object]], Sequence[Mapping[str, object]]]:
    """The must_include and must_not_include claim patterns of one query."""
    expect = cast(
        "Mapping[str, Mapping[str, Sequence[Mapping[str, object]]]]",
        load_query_expectation(query_id)["expect"],
    )
    claims = expect["claims"]
    return claims["must_include"], claims.get("must_not_include", [])


def node_patterns(query_id: str) -> Mapping[str, object]:
    """The `nodes` expectation of one query: must_include, must_not_visit and max_count."""
    raw_expect = load_query_expectation(query_id)["expect"]
    return cast("Mapping[str, Mapping[str, object]]", raw_expect).get("nodes", {})


def load_invariant_call(invariant_id: str, call_index: int) -> Mapping[str, object]:
    """One call of an invariant: its question and its `expect` block."""
    invariant = next(item for item in EXPECTED["invariants"] if item["id"] == invariant_id)
    return cast("Mapping[str, object]", invariant["calls"][call_index])


__all__ = [
    "EXPECTED",
    "forbidden_claims",
    "load_invariant_call",
    "load_query_expectation",
    "missing_claims",
    "node_failures",
    "node_patterns",
    "result_failures",
    "trait_failures",
]
