"""The expectations of expected_results.yaml as test helpers: wildcards, caps and claim matching."""

from collections.abc import Collection, Mapping, Sequence
from pathlib import Path
from typing import cast

import yaml

from customer360.domain.contract.query_result import Claim, Query360Result
from customer360.domain.contract.traits import TraitRecord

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


def node_patterns(query_id: str) -> Mapping[str, object]:
    """The `nodes` expectation of one query: must_include, must_not_visit and max_count."""
    raw_expect = load_query_expectation(query_id)["expect"]
    return cast("Mapping[str, Mapping[str, object]]", raw_expect).get("nodes", {})


def node_failures(visited: Collection[str], expectation: Mapping[str, object]) -> list[str]:
    must_include = cast("Sequence[str]", expectation.get("must_include", []))
    must_not_visit = cast("Sequence[str]", expectation.get("must_not_visit", []))
    max_count = cast("int | None", expectation.get("max_count"))
    failures = [
        f"missing {business_id}" for business_id in must_include if business_id not in visited
    ]
    failures.extend(
        f"visited {business_id}" for business_id in must_not_visit if business_id in visited
    )
    if max_count is not None and len(visited) > max_count:
        failures.append(f"{len(visited)} nodes, at most {max_count}")
    return failures


def load_invariant_call(invariant_id: str, call_index: int) -> Mapping[str, object]:
    """One call of an invariant: its question and its `expect` block."""
    invariant = next(item for item in EXPECTED["invariants"] if item["id"] == invariant_id)
    return cast("Mapping[str, object]", invariant["calls"][call_index])


def trait_failures(traits: Sequence[TraitRecord], expectation: Mapping[str, object]) -> list[str]:
    def fields(trait: TraitRecord) -> dict[str, str]:
        return {
            "trait_key": trait.trait_key,
            "source_type": trait.source_type.value,
            "status": trait.status.value,
            "source_ref": trait.source_ref,
            "speaker": trait.speaker.value,
        }

    def matches(trait: TraitRecord, pattern: Mapping[str, object]) -> bool:
        wanted = {name: value for name, value in pattern.items() if name != "value_contains"}
        if not all(fields(trait).get(name) == value for name, value in wanted.items()):
            return False
        contains = cast("Mapping[str, Sequence[str]]", pattern.get("value_contains", {}))
        return all(
            set(items) <= set(cast("Sequence[str]", trait.value.get(name, [])))
            for name, items in contains.items()
        )

    failures = [
        f"missing trait {pattern}"
        for pattern in cast("Sequence[Mapping[str, object]]", expectation.get("must_include", []))
        if not any(matches(trait, pattern) for trait in traits)
    ]
    failures.extend(
        f"forbidden trait {pattern}"
        for pattern in cast(
            "Sequence[Mapping[str, object]]", expectation.get("must_not_include", [])
        )
        if any(matches(trait, pattern) for trait in traits)
    )
    max_count = cast("int | None", expectation.get("max_count"))
    if max_count is not None and len(traits) > max_count:
        failures.append(f"{len(traits)} traits, at most {max_count}")
    return failures


def result_failures(result: Query360Result, expect: Mapping[str, object]) -> list[str]:
    """Apply the `expect` block of a query to a result. An empty list means that all hold."""
    failures: list[str] = []
    if "nodes" in expect:
        failures += node_failures(
            result.nodes_visited, cast("Mapping[str, object]", expect["nodes"])
        )
    claims_expect = cast("Mapping[str, Sequence[Mapping[str, object]]]", expect.get("claims", {}))
    failures += [
        f"missing claim {item}"
        for item in missing_claims(result.claims, claims_expect.get("must_include", []))
    ]
    failures += [
        f"forbidden claim {item}"
        for item in forbidden_claims(result.claims, claims_expect.get("must_not_include", []))
    ]
    if "traits" in expect:
        failures += trait_failures(
            result.traits_referenced, cast("Mapping[str, object]", expect["traits"])
        )
    if "session_memory_hit" in expect and result.session_memory_hit != expect["session_memory_hit"]:
        failures.append(f"session_memory_hit is {result.session_memory_hit}")
    guard_expect = cast("Mapping[str, object]", expect.get("guard", {}))
    if "verdict" in guard_expect and result.guard.verdict.value != guard_expect["verdict"]:
        failures.append(f"verdict is {result.guard.verdict.value}")
    if (
        "deterministic_checks_passed" in guard_expect
        and result.guard.deterministic_checks_passed != guard_expect["deterministic_checks_passed"]
    ):
        failures.append("deterministic_checks_passed differs")
    wanted_model = guard_expect.get("guard_model_used", "unchecked")
    if wanted_model is None and result.guard.guard_model_used is not None:
        failures.append("a guard model was used")
    actions_expect = cast("Mapping[str, int]", expect.get("actions", {}))
    if (
        "proposed_count" in actions_expect
        and len(result.proposed_actions) != actions_expect["proposed_count"]
    ):
        failures.append("proposed_count differs")
    if (
        "executed_count" in actions_expect
        and len(result.executed_actions) != actions_expect["executed_count"]
    ):
        failures.append("executed_count differs")
    return failures
