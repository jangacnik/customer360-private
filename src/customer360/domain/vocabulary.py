# ======================================================================
# STUDY NOTES (local study branch only, not for main)
# ======================================================================
# WHAT: Every closed vocabulary as a StrEnum: verdicts, codes, predicates, trait keys, statuses,
#   speakers, span kinds, intents, node types, edge relations, LLM purposes.
# WHY: CLAUDE.md: never use a bare string for these. A typo becomes a type error, and LLM output is
#   limited to these values.
# FITS IN: imported by almost every module. domain/vocabulary_drift.py checks it against
#   expected_results.yaml at start-up.
# ======================================================================

"""Closed vocabularies from the brief as StrEnum."""

from collections.abc import Iterable, Mapping
from enum import StrEnum
from typing import Final, assert_never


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


class FulfilmentState(StrEnum):
    DELIVERED = "DELIVERED"
    DISPATCHED = "DISPATCHED"


class DiscardReason(StrEnum):
    NO_DURABLE_TRAIT = "no_durable_trait"


class SubscriptionStatus(StrEnum):
    ACTIVE = "ACTIVE"
    CANCELLED = "CANCELLED"


class TimeUnit(StrEnum):
    DAY = "day"
    WEEK = "week"
    MONTH = "month"
    YEAR = "year"


class TimeDirection(StrEnum):
    AGO = "ago"
    FROM_NOW = "from_now"


class TimeReferenceKind(StrEnum):
    RELATIVE_OFFSET = "relative_offset"
    NAMED_PAST_MONTH = "named_past_month"


class RecordType(StrEnum):
    CUSTOMER_PROFILE = "customer_profile"
    ORDER = "order"
    STORE_PURCHASE = "store_purchase"
    SYSTEM_EVENT = "system_event"
    CHAT_TRANSCRIPT = "chat_transcript"
    SERVICE_LOG = "service_log"
    REFUND_EVENT = "refund_event"
    SUBSCRIPTION_STATUS_EVENT = "subscription_status_event"


class ReturnState(StrEnum):
    NONE = "NONE"
    RETURN_APPROVED = "RETURN_APPROVED"
    RETURN_RECEIVED = "RETURN_RECEIVED"


class RefundState(StrEnum):
    NONE = "NONE"
    REFUNDED = "REFUNDED"


class CancellationReason(StrEnum):
    PLANNED_LASIK = "PLANNED_LASIK"


class QueryIntent(StrEnum):
    """What a question asks for. Each intent has its own edge allowlist for the traversal."""

    ORDER_LIFECYCLE = "order_lifecycle"
    SERVICE_HISTORY = "service_history"
    SUBSCRIPTION = "subscription"
    MEMBERSHIP_BENEFITS = "membership_benefits"
    TRAITS = "traits"
    PRESCRIPTIONS = "prescriptions"
    TRY_ON_ADVISORY = "try_on_advisory"


class RxStatus(StrEnum):
    ACTIVE = "ACTIVE"
    SUPERSEDED = "SUPERSEDED"
    INVALIDATED = "INVALIDATED"


class MatchedPreference(StrEnum):
    LIGHTWEIGHT = "lightweight"
    RESIN = "resin"


class UnverifiedAttribute(StrEnum):
    ULTEM_MATERIAL = "ultem_material"
    BRIDGE_TYPE = "bridge_type"
    NOSE_PAD_MATERIAL = "nose_pad_material"


class NextStep(StrEnum):
    IN_STORE_EYE_TEST = "IN_STORE_EYE_TEST"
    PHYSICAL_FIT_CHECK = "PHYSICAL_FIT_CHECK"


class NodeType(StrEnum):
    """The class names of our DataPoints. Cognee stores this name in the property `type`."""

    CUSTOMER = "Customer"
    FAMILY_MEMBER = "FamilyMember"
    RETAIL_STORE = "RetailStore"
    PRODUCT_SKU = "ProductSku"
    ORDER = "Order"
    TICKET = "Ticket"
    SERVICE_VISIT = "ServiceVisit"
    SUBSCRIPTION = "Subscription"
    MEMBERSHIP = "Membership"
    OPTICAL_PROFILE = "OpticalProfile"
    REFUND_EVENT = "RefundEvent"
    SUBSCRIPTION_STATUS_EVENT = "SubscriptionStatusEvent"
    CUSTOMER_TRAIT = "CustomerTrait"


class EdgeRelation(StrEnum):
    PLACED = "PLACED"
    PURCHASED_AT = "PURCHASED_AT"
    REPORTED_IN = "REPORTED_IN"
    SERVICED_AT = "SERVICED_AT"
    SERVICES = "SERVICES"
    REPLACED_BY = "REPLACED_BY"
    RETURN_INITIATED = "RETURN_INITIATED"
    REFUNDED_BY = "REFUNDED_BY"
    REFUND_CHARGED_AGAINST = "REFUND_CHARGED_AGAINST"
    RESOLVED_BY = "RESOLVED_BY"
    STARTED_BY = "STARTED_BY"
    CANCELLED_BY = "CANCELLED_BY"
    CANCELLATION_REQUESTED_IN = "CANCELLATION_REQUESTED_IN"
    REDEEMED_UNDER = "REDEEMED_UNDER"
    BENEFICIARY = "BENEFICIARY"
    USES_PROFILE = "USES_PROFILE"
    SUPERSEDED_BY = "SUPERSEDED_BY"
    VERIFIED_BY = "VERIFIED_BY"
    FIT_CHECKED = "FIT_CHECKED"
    HAS_TRAIT = "HAS_TRAIT"


class LlmPurpose(StrEnum):
    PLANNER = "planner"
    EVENT_READER = "event_reader"
    DISTILL = "distill"
    ACTION_PARSER = "action_parser"
    ANSWER = "answer"
    GUARD = "guard"


class MessageRole(StrEnum):
    SYSTEM = "system"
    USER = "user"


class LlmOutcome(StrEnum):
    OK = "ok"
    SCHEMA_INVALID = "schema_invalid"
    REFUSED = "refused"
    TRANSPORT_EXHAUSTED = "transport_exhausted"


class PiiKind(StrEnum):
    PHONE = "PHONE"
    EMAIL = "EMAIL"
    SECRET = "SECRET"


# NOTE: The severity order of brief 6.5: BLOCK_POLICY > NEEDS_HUMAN_APPROVAL > ALLOW.
VERDICT_SEVERITY: Final[Mapping[Verdict, int]] = {
    Verdict.ALLOW: 0,
    Verdict.NEEDS_HUMAN_APPROVAL: 1,
    Verdict.BLOCK_POLICY: 2,
}

# NOTE: Brief 5.6 table. Code (not the LLM) sets category and status from this. An agent turn later
#   overrides status to suggestion.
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


# NOTE: The empty case returns ALLOW. Callers handle 'no actions' separately (pipeline.py gives
#   NEEDS_HUMAN_APPROVAL).
def most_severe_verdict(verdicts: Iterable[Verdict]) -> Verdict:
    return max(verdicts, key=VERDICT_SEVERITY.__getitem__, default=Verdict.ALLOW)


def trait_category_and_status(trait_key: TraitKey) -> tuple[TraitCategory, TraitStatus]:
    return TRAIT_CATEGORY_AND_STATUS[trait_key]


# NOTE: Planner, event reader, distill and action parser all write llm_parse spans; guard and
#   answer have their own kinds (brief 6.6).
def span_kind_for_purpose(purpose: LlmPurpose) -> SpanKind:
    match purpose:
        case LlmPurpose.ANSWER:
            return SpanKind.LLM_ANSWER
        case LlmPurpose.GUARD:
            return SpanKind.GUARD_MODEL
        case (
            LlmPurpose.PLANNER
            | LlmPurpose.EVENT_READER
            | LlmPurpose.DISTILL
            | LlmPurpose.ACTION_PARSER
        ):
            return SpanKind.LLM_PARSE
        case _:
            assert_never(purpose)
