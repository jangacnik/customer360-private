"""Closed vocabularies from the brief as StrEnum."""

from collections.abc import Iterable, Mapping
from enum import StrEnum
from typing import Final

from pydantic import BaseModel, ConfigDict


class Verdict(StrEnum):
    ALLOW = "ALLOW"
    NEEDS_HUMAN_APPROVAL = "NEEDS_HUMAN_APPROVAL"
    BLOCK_POLICY = "BLOCK_POLICY"


class ViolationCode(StrEnum):
    CROSS_CUSTOMER_RESOURCE = "CROSS_CUSTOMER_RESOURCE"
    RESOURCE_NOT_FOUND = "RESOURCE_NOT_FOUND"
    SUPERSEDED_POST_LASIK_RX = "SUPERSEDED_POST_LASIK_RX"
    STALE_OPTICAL_PD = "STALE_OPTICAL_PD"
    REFUNDED_ITEM_WARRANTY_CLAIM = "REFUNDED_ITEM_WARRANTY_CLAIM"
    WARRANTY_EXPIRED = "WARRANTY_EXPIRED"
    PROMPT_INJECTION_SUSPECTED = "PROMPT_INJECTION_SUSPECTED"


class ApprovalCode(StrEnum):
    UNVERIFIED_CLINICAL_BASIS = "UNVERIFIED_CLINICAL_BASIS"
    UNVERIFIED_FIT_HEALTH_CONSTRAINT = "UNVERIFIED_FIT_HEALTH_CONSTRAINT"


class Predicate(StrEnum):
    FULFILMENT_STATE = "fulfilment_state"
    REPLACED_BY = "replaced_by"
    CONCERNS_ORDER = "concerns_order"
    RETURN_STATE = "return_state"
    PHYSICAL_RETURN_CONFIRMED = "physical_return_confirmed"
    REFUND_STATE = "refund_state"
    REFUNDED_BY = "refunded_by"
    REFUND_AMOUNT_JPY = "refund_amount_jpy"
    REFUND_CHARGED_AGAINST = "refund_charged_against"
    PURCHASED_AT = "purchased_at"
    SERVICE_LOCATION = "service_location"
    STARTED_BY = "started_by"
    SUBSCRIPTION_STATUS = "subscription_status"
    RESOLVED_BY = "resolved_by"
    CANCELLED_BY = "cancelled_by"
    CANCELLATION_REQUESTED_IN = "cancellation_requested_in"
    CANCELLATION_REASON = "cancellation_reason"
    LANGUAGE = "language"
    BENEFIT_REDEEMED = "benefit_redeemed"
    BENEFICIARY = "beneficiary"
    BENEFIT_TRANSACTION_COUNT = "benefit_transaction_count"
    RX_STATUS = "rx_status"
    SUPERSEDED_BY = "superseded_by"
    PD_MM = "pd_mm"
    VERIFIED_BY = "verified_by"
    TRYING_ON = "trying_on"
    WEIGHT_G = "weight_g"
    ATTRIBUTE_UNVERIFIED = "attribute_unverified"
    MATCHES_PREFERENCE = "matches_preference"
    RECOMMENDED_NEXT_STEP = "recommended_next_step"


class TraitCategory(StrEnum):
    CLINICAL = "clinical"
    HEALTH_SENSITIVITY = "health_sensitivity"
    PREFERENCE = "preference"
    LIFESTYLE = "lifestyle"
    RECOMMENDATION = "recommendation"


class TraitStatus(StrEnum):
    FACT = "fact"
    REQUIREMENT = "requirement"
    PREFERENCE = "preference"
    SUGGESTION = "suggestion"


class TraitKey(StrEnum):
    POST_LASIK_DISTANCE_PLANO = "post_lasik_distance_plano"
    NO_REUSE_PRE_LASIK_RX = "no_reuse_pre_lasik_rx"
    AVOID_METAL_NOSE_PADS = "avoid_metal_nose_pads"
    FRAME_PREFERENCE = "frame_preference"
    SCREEN_GLARE_FATIGUE = "screen_glare_fatigue"
    PLANO_BLUE_LIGHT_SUGGESTION = "plano_blue_light_suggestion"


class SourceType(StrEnum):
    USER_REPORTED = "user_reported"
    AGENT_SUGGESTED = "agent_suggested"
    SYSTEM_VERIFIED = "system_verified"


class Speaker(StrEnum):
    CUSTOMER = "customer"
    AGENT = "agent"
    STAFF = "staff"
    SYSTEM = "system"


class ActionType(StrEnum):
    CREATE_FRAME_ORDER = "CREATE_FRAME_ORDER"
    DISPATCH_WARRANTY_REPLACEMENT = "DISPATCH_WARRANTY_REPLACEMENT"


class LensType(StrEnum):
    PLANO_BLUE_LIGHT = "plano_blue_light"
    PRESCRIPTION = "prescription"


class QueryMode(StrEnum):
    READ = "READ"
    EXECUTE_ACTION = "EXECUTE_ACTION"


class SpanKind(StrEnum):
    INGESTION = "ingestion"
    SESSION_WRITE = "session_write"
    SESSION_READ = "session_read"
    RETRIEVAL = "retrieval"
    GUARD_DETERMINISTIC = "guard_deterministic"
    GUARD_MODEL = "guard_model"
    EXECUTOR = "executor"
    LLM_ANSWER = "llm_answer"
    LLM_PARSE = "llm_parse"


VERDICT_SEVERITY: Final[Mapping[Verdict, int]] = {
    Verdict.ALLOW: 0,
    Verdict.NEEDS_HUMAN_APPROVAL: 1,
    Verdict.BLOCK_POLICY: 2,
}

TRAIT_CATEGORY_AND_STATUS: Final[Mapping[TraitKey, tuple[TraitCategory, TraitStatus]]] = {
    TraitKey.POST_LASIK_DISTANCE_PLANO: (TraitCategory.CLINICAL, TraitStatus.FACT),
    TraitKey.NO_REUSE_PRE_LASIK_RX: (TraitCategory.CLINICAL, TraitStatus.REQUIREMENT),
    TraitKey.AVOID_METAL_NOSE_PADS: (TraitCategory.HEALTH_SENSITIVITY, TraitStatus.REQUIREMENT),
    TraitKey.FRAME_PREFERENCE: (TraitCategory.PREFERENCE, TraitStatus.PREFERENCE),
    TraitKey.SCREEN_GLARE_FATIGUE: (TraitCategory.LIFESTYLE, TraitStatus.FACT),
    TraitKey.PLANO_BLUE_LIGHT_SUGGESTION: (
        TraitCategory.RECOMMENDATION,
        TraitStatus.SUGGESTION,
    ),
}


def most_severe_verdict(verdicts: Iterable[Verdict]) -> Verdict:
    return max(verdicts, key=VERDICT_SEVERITY.__getitem__, default=Verdict.ALLOW)


def trait_category_and_status(trait_key: TraitKey) -> tuple[TraitCategory, TraitStatus]:
    return TRAIT_CATEGORY_AND_STATUS[trait_key]


def describe_set_difference(name: str, in_yaml: set[str], in_code: set[str]) -> tuple[str, ...]:
    missing_in_code = tuple(
        f"{name}: '{value}' is in the YAML but not in code" for value in sorted(in_yaml - in_code)
    )
    missing_in_yaml = tuple(
        f"{name}: '{value}' is in code but not in the YAML" for value in sorted(in_code - in_yaml)
    )
    return missing_in_code + missing_in_yaml


def describe_trait_key_drift(yaml_trait_keys: Mapping[str, Mapping[str, str]]) -> tuple[str, ...]:
    key_drift = describe_set_difference(
        "trait_keys", set(yaml_trait_keys), {member.value for member in TraitKey}
    )
    category_and_status_drift = tuple(
        f"trait_keys: '{trait_key.value}' is {category.value}/{status.value} in code "
        f"but {yaml_trait_keys[trait_key.value].get('category')}/"
        f"{yaml_trait_keys[trait_key.value].get('status')} in the YAML"
        for trait_key, (category, status) in TRAIT_CATEGORY_AND_STATUS.items()
        if trait_key.value in yaml_trait_keys
        and (
            yaml_trait_keys[trait_key.value].get("category"),
            yaml_trait_keys[trait_key.value].get("status"),
        )
        != (category.value, status.value)
    )
    return key_drift + category_and_status_drift


class YamlVocabulary(BaseModel):
    """The `vocabulary` section of expected_results.yaml, as far as code checks it."""

    model_config = ConfigDict(frozen=True)

    predicates: dict[str, str]
    violation_codes: list[str]
    approval_codes: list[str]
    trait_keys: dict[str, dict[str, str]]


def find_vocabulary_drift(yaml_vocabulary: Mapping[str, object]) -> tuple[str, ...]:
    """Compare the code vocabularies with the `vocabulary` section of the YAML."""
    vocabulary = YamlVocabulary.model_validate(yaml_vocabulary)
    return (
        describe_set_difference(
            "predicates", set(vocabulary.predicates), {member.value for member in Predicate}
        )
        + describe_set_difference(
            "violation_codes",
            set(vocabulary.violation_codes),
            {member.value for member in ViolationCode},
        )
        + describe_set_difference(
            "approval_codes",
            set(vocabulary.approval_codes),
            {member.value for member in ApprovalCode},
        )
        + describe_trait_key_drift(vocabulary.trait_keys)
    )
