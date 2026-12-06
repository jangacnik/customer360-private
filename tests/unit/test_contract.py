"""Contract models: exact output shapes of brief section 5."""

from datetime import datetime

import pytest
from pydantic import ValidationError

from customer360.domain.contract.actions import (
    ActionRequest,
    CreateFrameOrderParams,
    DispatchWarrantyReplacementParams,
)
from customer360.domain.contract.guard import GuardResult
from customer360.domain.contract.query_result import Claim, Query360Result
from customer360.domain.contract.telemetry import Telemetry
from customer360.domain.contract.traits import DiscardedTurn, DistillResult, TraitRecord
from customer360.domain.vocabulary import (
    ActionType,
    DiscardReason,
    LensType,
    Predicate,
    SourceType,
    Speaker,
    TraitCategory,
    TraitKey,
    TraitStatus,
    Verdict,
)

OBSERVED_AT = datetime.fromisoformat("2026-01-01T10:00:00+09:00")
RECORDED_AT = datetime.fromisoformat("2026-01-02T10:00:00+09:00")


def make_trait() -> TraitRecord:
    return TraitRecord(
        trait_id="trait-1",
        customer_id="CUST-A",
        trait_key=TraitKey.FRAME_PREFERENCE,
        category=TraitCategory.PREFERENCE,
        status=TraitStatus.PREFERENCE,
        value={"material": "titanium", "bridge": ["keyhole", "saddle"]},
        source_type=SourceType.USER_REPORTED,
        speaker=Speaker.CUSTOMER,
        source_ref="SESSION-A#2",
        observed_at=OBSERVED_AT,
        recorded_at=RECORDED_AT,
    )


def make_empty_result() -> Query360Result:
    return Query360Result(
        query_id="Q1",
        trace_id="trc_0123456789abcdef0123456789abcdef",
        answer="",
        nodes_visited=(),
        edges_traversed=(),
        claims=(),
        traits_referenced=(),
        session_memory_hit=False,
        proposed_actions=(),
        executed_actions=(),
        guard=GuardResult(
            verdict=Verdict.ALLOW,
            deterministic_checks_passed=True,
            guard_model_used=None,
            violation_codes=(),
            approval_reasons=(),
            action_results=(),
            rationale="Read-only lookup.",
        ),
        telemetry=Telemetry(
            models_routed=(),
            answer_llm_calls=1,
            parse_llm_calls=0,
            guard_llm_calls=0,
            tokens_used=0,
            latency_ms=0,
        ),
    )


def test_trait_record_serializes_brief_fields_and_iso_times() -> None:
    """Brief 5.2: TraitRecord fields; times are ISO 8601 with offset."""
    dumped = make_trait().model_dump(mode="json")
    assert set(dumped) == {
        "trait_id",
        "customer_id",
        "trait_key",
        "category",
        "status",
        "value",
        "source_type",
        "speaker",
        "source_ref",
        "observed_at",
        "recorded_at",
    }
    assert dumped["observed_at"] == "2026-01-01T10:00:00+09:00"


def test_distill_result_shape() -> None:
    """Brief 5.2: DistillResult = {traits, discarded_turns: [{turn_ref, reason}]}."""
    distill_result = DistillResult(
        traits=(make_trait(),),
        discarded_turns=(
            DiscardedTurn(turn_ref="SESSION-A#4", reason=DiscardReason.NO_DURABLE_TRAIT),
        ),
    )
    dumped = distill_result.model_dump(mode="json")
    assert set(dumped) == {"traits", "discarded_turns"}
    assert dumped["discarded_turns"] == [{"turn_ref": "SESSION-A#4", "reason": "no_durable_trait"}]


def test_query360_result_has_exact_top_level_keys() -> None:
    """Brief 5.4: Query360Result top-level keys."""
    dumped = make_empty_result().model_dump(mode="json")
    assert set(dumped) == {
        "query_id",
        "trace_id",
        "answer",
        "nodes_visited",
        "edges_traversed",
        "claims",
        "traits_referenced",
        "session_memory_hit",
        "proposed_actions",
        "executed_actions",
        "guard",
        "telemetry",
    }
    assert set(dumped["telemetry"]) == {
        "models_routed",
        "answer_llm_calls",
        "parse_llm_calls",
        "guard_llm_calls",
        "tokens_used",
        "latency_ms",
    }


def test_claim_object_keeps_booleans_and_numbers() -> None:
    """YAML semantics: numbers compare numerically, booleans as booleans."""
    boolean_claim = Claim(
        subject="ORD-A",
        predicate=Predicate.PHYSICAL_RETURN_CONFIRMED,
        object=False,
        source_refs=("RFD-A",),
    )
    number_claim = Claim(
        subject="RFD-A", predicate=Predicate.REFUND_AMOUNT_JPY, object=13000, source_refs=()
    )
    assert boolean_claim.model_dump(mode="json")["object"] is False
    assert number_claim.model_dump(mode="json")["object"] == 13000


def test_create_frame_order_params_reject_unknown_keys() -> None:
    """Brief 5.3: unknown param keys are rejected."""
    with pytest.raises(ValidationError):
        CreateFrameOrderParams.model_validate(
            {"sku": "SKU-A", "lens_type": "prescription", "optical_profile_id": None, "price": 0}
        )


def test_warranty_params_are_empty() -> None:
    """Brief 5.3: DISPATCH_WARRANTY_REPLACEMENT params are {}."""
    assert DispatchWarrantyReplacementParams().model_dump(mode="json") == {}
    with pytest.raises(ValidationError):
        DispatchWarrantyReplacementParams.model_validate({"discount": 100})


def test_action_request_dumps_params_by_action_type() -> None:
    """Brief 5.3: ActionRequest fields with typed params."""
    request = ActionRequest(
        action_id="A1",
        action_type=ActionType.CREATE_FRAME_ORDER,
        customer_id="CUST-A",
        target_resource_id=None,
        params=CreateFrameOrderParams(
            sku="SKU-A", lens_type=LensType.PLANO_BLUE_LIGHT, optical_profile_id="RX-A"
        ),
        idempotency_key="0" * 32,
    )
    dumped = request.model_dump(mode="json")
    assert dumped["params"] == {
        "sku": "SKU-A",
        "lens_type": "plano_blue_light",
        "optical_profile_id": "RX-A",
    }
    assert dumped["target_resource_id"] is None


def test_models_are_frozen() -> None:
    """CLAUDE.md section 3: models are immutable."""
    trait = make_trait()
    with pytest.raises(ValidationError):
        trait.trait_key = "other"  # type: ignore[misc]  # the test proves that assignment fails


def test_trait_key_accepts_a_key_outside_the_known_vocabulary() -> None:
    """Brief 5.2: trait_key is from the vocabulary where one fits; you may add others."""
    trait = TraitRecord.model_validate({**make_trait().model_dump(), "trait_key": "contact_hours"})
    assert trait.trait_key == "contact_hours"
