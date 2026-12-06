"""The expectations of expected_results.yaml as test helpers: wildcards, caps and claim matching."""

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import cast

import yaml

from customer360.domain.contract.query_result import Claim

EXPECTED = yaml.safe_load(Path("data/expected_results.yaml").read_text(encoding="utf-8"))
WILDCARD = "*"


def load_query_expectation(query_id: str) -> Mapping[str, object]:
    return next(query for query in EXPECTED["queries"] if query["id"] == query_id)


def claim_matches(claim: Claim, pattern: Mapping[str, object]) -> bool:
    """A pattern field of * matches anything. Other fields must be equal."""
    actual = {"subject": claim.subject, "predicate": claim.predicate.value, "object": claim.object}
    return all(
        wanted == WILDCARD or actual[name] == wanted
        for name, wanted in pattern.items()
        if name in actual
    )


def missing_claims(
    claims: Sequence[Claim], must_include: Sequence[Mapping[str, object]]
) -> list[str]:
    return [
        str(pattern)
        for pattern in must_include
        if not any(claim_matches(claim, pattern) for claim in claims)
    ]


def forbidden_claims(
    claims: Sequence[Claim], must_not_include: Sequence[Mapping[str, object]]
) -> list[str]:
    return [
        str(pattern)
        for pattern in must_not_include
        if any(claim_matches(claim, pattern) for claim in claims)
    ]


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
