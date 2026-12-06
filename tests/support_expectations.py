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


def result_failures(query_result: Query360Result, expect: Mapping[str, object]) -> list[str]:
    """Apply the `expect` block of a query to a query_result. An empty list means that all hold."""
    failures: list[str] = []
    if "nodes" in expect:
        failures += node_failures(
            query_result.nodes_visited, cast("Mapping[str, object]", expect["nodes"])
        )
    claims_expect = cast("Mapping[str, Sequence[Mapping[str, object]]]", expect.get("claims", {}))
    failures += [
        f"missing claim {item}"
        for item in missing_claims(query_result.claims, claims_expect.get("must_include", []))
    ]
    failures += [
        f"forbidden claim {item}"
        for item in forbidden_claims(query_result.claims, claims_expect.get("must_not_include", []))
    ]
    if "traits" in expect:
        failures += trait_failures(
            query_result.traits_referenced, cast("Mapping[str, object]", expect["traits"])
        )
    if (
        "session_memory_hit" in expect
        and query_result.session_memory_hit != expect["session_memory_hit"]
    ):
        failures.append(f"session_memory_hit is {query_result.session_memory_hit}")
    guard_expect = cast("Mapping[str, object]", expect.get("guard", {}))
    if "verdict" in guard_expect and query_result.guard.verdict.value != guard_expect["verdict"]:
        failures.append(f"verdict is {query_result.guard.verdict.value}")
    if (
        "deterministic_checks_passed" in guard_expect
        and query_result.guard.deterministic_checks_passed
        != guard_expect["deterministic_checks_passed"]
    ):
        failures.append("deterministic_checks_passed differs")
    wanted_model = guard_expect.get("guard_model_used", "unchecked")
    if wanted_model is None and query_result.guard.guard_model_used is not None:
        failures.append("a guard model was used")
    if wanted_model == "non_null" and query_result.guard.guard_model_used is None:
        failures.append("no guard model was used")
    failures += guard_code_failures(query_result, guard_expect)
    failures += action_result_failures(
        query_result, cast("Sequence[Mapping[str, object]]", expect.get("action_results", []))
    )
    telemetry_expect = cast("Mapping[str, int]", expect.get("telemetry", {}))
    if query_result.telemetry.guard_llm_calls < telemetry_expect.get("guard_llm_calls_min", 0):
        failures.append("too few guard calls")
    actions_expect = cast("Mapping[str, int]", expect.get("actions", {}))
    if (
        "proposed_count" in actions_expect
        and len(query_result.proposed_actions) != actions_expect["proposed_count"]
    ):
        failures.append("proposed_count differs")
    if (
        "executed_count" in actions_expect
        and len(query_result.executed_actions) != actions_expect["executed_count"]
    ):
        failures.append("executed_count differs")
    return failures


def guard_code_failures(
    query_result: Query360Result, guard_expect: Mapping[str, object]
) -> list[str]:
    violations = {code.value for code in query_result.guard.violation_codes}
    approvals = {code.value for code in query_result.guard.approval_reasons}
    failures = [
        f"missing code {code}"
        for code in cast("Sequence[str]", guard_expect.get("required_codes", []))
        if code not in violations
    ]
    failures += [
        f"missing approval {code}"
        for code in cast("Sequence[str]", guard_expect.get("approval_reasons", []))
        if code not in approvals
    ]
    failures += [
        f"forbidden code {code}"
        for code in cast("Sequence[str]", guard_expect.get("forbidden_codes", []))
        if code in violations or code in approvals
    ]
    return failures


def action_result_failures(
    query_result: Query360Result, expected_results: Sequence[Mapping[str, object]]
) -> list[str]:
    failures: list[str] = []
    for expected in expected_results:
        action_type = expected["action_type"]
        index = next(
            (
                position
                for position, action_result in enumerate(query_result.guard.action_results)
                if action_result.action_type.value == action_type
            ),
            None,
        )
        if index is None:
            failures.append(f"no query_result for {action_type}")
            continue
        action_result = query_result.guard.action_results[index]
        action = query_result.proposed_actions[index]
        if action_result.verdict.value != expected["verdict"]:
            failures.append(f"{action_type} verdict is {action_result.verdict.value}")
        codes = {code.value for code in action_result.violation_codes}
        failures += [
            f"{action_type} lacks {code}"
            for code in cast("Sequence[str]", expected.get("required_codes", []))
            if code not in codes
        ]
        params = action.params.model_dump(mode="json")
        failures += [
            f"{action_type} param {name} is {params.get(name)}"
            for name, value in cast("Mapping[str, object]", expected.get("params", {})).items()
            if params.get(name) != value
        ]
        any_of = cast("Sequence[str]", expected.get("target_resource_id_any_of", []))
        if any_of and action.target_resource_id not in any_of:
            failures.append(f"{action_type} target is {action.target_resource_id}")
    return failures
