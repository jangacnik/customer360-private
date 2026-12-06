"""Idempotency key: the exact formula of brief 5.3."""

import hashlib
import json

from hypothesis import given
from hypothesis import strategies as strategy

from customer360.domain.contract.actions import (
    CreateFrameOrderParams,
    DispatchWarrantyReplacementParams,
)
from customer360.domain.vocabulary import ActionType, LensType
from customer360.executor.idempotency import canonical_json, make_idempotency_key

FRAME_PARAMS = CreateFrameOrderParams(
    sku="SKU-A", lens_type=LensType.PRESCRIPTION, optical_profile_id="RX-A"
)


def test_key_matches_brief_formula() -> None:
    """Brief 5.3: sha256(customer_id | action_type | target | canonical_json(params) | session)."""
    canonical_params = json.dumps(
        {"lens_type": "prescription", "optical_profile_id": "RX-A", "sku": "SKU-A"},
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
    joined = "|".join(("CUST-A", "CREATE_FRAME_ORDER", "", canonical_params, "SESSION-A"))
    expected = hashlib.sha256(joined.encode("utf-8")).hexdigest()[:32]
    key = make_idempotency_key(
        customer_id="CUST-A",
        action_type=ActionType.CREATE_FRAME_ORDER,
        target_resource_id=None,
        params=FRAME_PARAMS,
        active_session_id="SESSION-A",
    )
    assert key == expected


def test_null_target_and_null_session_become_empty_strings() -> None:
    """Brief 5.3 (interpretation): a null value is the empty string."""
    joined = "|".join(("CUST-A", "DISPATCH_WARRANTY_REPLACEMENT", "", "{}", ""))
    expected = hashlib.sha256(joined.encode("utf-8")).hexdigest()[:32]
    key = make_idempotency_key(
        customer_id="CUST-A",
        action_type=ActionType.DISPATCH_WARRANTY_REPLACEMENT,
        target_resource_id=None,
        params=DispatchWarrantyReplacementParams(),
        active_session_id=None,
    )
    assert key == expected


def test_null_param_becomes_empty_string_in_canonical_json() -> None:
    """Brief 5.3 (interpretation): a null value is the empty string, also inside params."""
    params = CreateFrameOrderParams(
        sku="SKU-A", lens_type=LensType.PLANO_BLUE_LIGHT, optical_profile_id=None
    )
    assert canonical_json(params) == (
        '{"lens_type":"plano_blue_light","optical_profile_id":"","sku":"SKU-A"}'
    )


@given(session_a=strategy.text(min_size=1), session_b=strategy.text(min_size=1))
def test_key_is_32_hex_and_differs_only_when_inputs_differ(session_a: str, session_b: str) -> None:
    """Brief 5.3 and INV-6: same inputs, same key; another session, another key."""

    def key_for(session: str) -> str:
        return make_idempotency_key(
            customer_id="CUST-A",
            action_type=ActionType.CREATE_FRAME_ORDER,
            target_resource_id=None,
            params=FRAME_PARAMS,
            active_session_id=session,
        )

    key_a = key_for(session_a)
    assert len(key_a) == 32
    assert all(character in "0123456789abcdef" for character in key_a)
    assert key_a == key_for(session_a)
    assert (key_a == key_for(session_b)) == (session_a == session_b)
