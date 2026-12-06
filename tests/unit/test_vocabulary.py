"""Closed vocabularies from the brief, and the start-up drift check against the YAML."""

from pathlib import Path

import yaml

from customer360.domain.vocabulary import (
    ActionType,
    ApprovalCode,
    LensType,
    Predicate,
    QueryMode,
    SourceType,
    SpanKind,
    Speaker,
    TraitCategory,
    TraitKey,
    TraitStatus,
    Verdict,
    ViolationCode,
    most_severe_verdict,
    trait_category_and_status,
)
from customer360.domain.vocabulary_drift import YamlVocabulary, find_vocabulary_drift

EXPECTED_RESULTS_PATH = Path("data/expected_results.yaml")


def load_expected_vocabulary() -> YamlVocabulary:
    with EXPECTED_RESULTS_PATH.open(encoding="utf-8") as expected_file:
        return YamlVocabulary.model_validate(yaml.safe_load(expected_file)["vocabulary"])


def test_verdict_severity_order() -> None:
    """Brief 6.5: BLOCK_POLICY > NEEDS_HUMAN_APPROVAL > ALLOW."""
    assert most_severe_verdict((Verdict.ALLOW, Verdict.BLOCK_POLICY)) == Verdict.BLOCK_POLICY
    assert (
        most_severe_verdict((Verdict.NEEDS_HUMAN_APPROVAL, Verdict.ALLOW))
        == Verdict.NEEDS_HUMAN_APPROVAL
    )


def test_most_severe_verdict_of_no_verdicts_is_allow() -> None:
    """Brief 6.5: a request with no rule findings is ALLOW."""
    assert most_severe_verdict(()) == Verdict.ALLOW


def test_enums_hold_exact_brief_values() -> None:
    """Brief 5.2, 5.3, 5.4 and 6.6: exact enum values."""
    assert {member.value for member in SourceType} == {
        "user_reported",
        "agent_suggested",
        "system_verified",
    }
    assert {member.value for member in Speaker} == {"customer", "agent", "staff", "system"}
    assert {member.value for member in TraitCategory} == {
        "clinical",
        "health_sensitivity",
        "preference",
        "lifestyle",
        "recommendation",
    }
    assert {member.value for member in TraitStatus} == {
        "fact",
        "requirement",
        "preference",
        "suggestion",
    }
    assert {member.value for member in ActionType} == {
        "CREATE_FRAME_ORDER",
        "DISPATCH_WARRANTY_REPLACEMENT",
    }
    assert {member.value for member in LensType} == {"plano_blue_light", "prescription"}
    assert {member.value for member in QueryMode} == {"READ", "EXECUTE_ACTION"}
    assert {member.value for member in SpanKind} == {
        "ingestion",
        "session_write",
        "session_read",
        "retrieval",
        "guard_deterministic",
        "guard_model",
        "executor",
        "llm_answer",
        "llm_parse",
    }


def test_known_trait_keys_have_brief_category_and_status() -> None:
    """Brief 5.6: each trait key has a fixed category and status."""
    assert trait_category_and_status(TraitKey.PLANO_BLUE_LIGHT_SUGGESTION) == (
        TraitCategory.RECOMMENDATION,
        TraitStatus.SUGGESTION,
    )
    assert trait_category_and_status(TraitKey.AVOID_METAL_NOSE_PADS) == (
        TraitCategory.HEALTH_SENSITIVITY,
        TraitStatus.REQUIREMENT,
    )


def test_no_drift_against_expected_results_yaml() -> None:
    """Plan D-14: the enums in code match the vocabularies in the YAML."""
    assert find_vocabulary_drift(load_expected_vocabulary().model_dump()) == ()


def test_drift_check_reports_a_code_missing_from_code() -> None:
    """Plan D-14: a code that the YAML adds and the code lacks is reported."""
    vocabulary = load_expected_vocabulary()
    changed = vocabulary.model_copy(
        update={"violation_codes": (*vocabulary.violation_codes, "NEW_POLICY_CODE")}
    )
    drift = find_vocabulary_drift(changed.model_dump())
    assert any("NEW_POLICY_CODE" in message for message in drift)


def test_drift_check_reports_a_changed_trait_status() -> None:
    """Plan D-14: a trait key whose status differs from the YAML is reported."""
    vocabulary = load_expected_vocabulary()
    trait_keys = dict(vocabulary.trait_keys)
    trait_keys["screen_glare_fatigue"] = {
        **trait_keys["screen_glare_fatigue"],
        "status": "preference",
    }
    drift = find_vocabulary_drift(
        vocabulary.model_copy(update={"trait_keys": trait_keys}).model_dump()
    )
    assert any("screen_glare_fatigue" in message for message in drift)


def test_predicates_violation_and_approval_codes_cover_the_yaml() -> None:
    """Brief 5.5 and 6.5: every predicate and code in the YAML exists in code."""
    vocabulary = load_expected_vocabulary()
    assert {member.value for member in Predicate} == set(vocabulary.predicates)
    assert {member.value for member in ViolationCode} == set(vocabulary.violation_codes)
    assert {member.value for member in ApprovalCode} == set(vocabulary.approval_codes)
