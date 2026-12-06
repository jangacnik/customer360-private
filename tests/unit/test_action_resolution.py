"""Action resolution: slots of the parser become ActionRequest items with business IDs."""

import re

from test_advisory_claims import LIVE_TURNS

from customer360.domain.action_slots import ActionSlots
from customer360.domain.contract.actions import (
    ActionRequest,
    CreateFrameOrderParams,
    DispatchWarrantyReplacementParams,
)
from customer360.domain.result import Err, Ok
from customer360.domain.vocabulary import ActionType, LensType
from customer360.executor.idempotency import make_idempotency_key
from customer360.guards.action_resolution import MissingSlot, resolve_actions
from customer360.retrieval.snapshot import CustomerSnapshot
from customer360.retrieval.trait_records import read_traits
from support_graph import ALL_RECORDS, CUSTOMER_ID, STEP_ONE, build_graph, snapshot_of
from support_traits import good_traits

SESSION_ID = "SESSION-GINZA-LIVE-99"
BEFORE_VISIT = snapshot_of(build_graph(STEP_ONE, None, good_traits()))
AFTER_VISIT = snapshot_of(build_graph(ALL_RECORDS, None, good_traits()))


def create_slots(
    lens_type: LensType | None = LensType.PLANO_BLUE_LIGHT,
    sku: str | None = "AU2090T-1A",
    profile_id: str | None = None,
    refers_to_original: bool = False,
) -> ActionSlots:
    return ActionSlots(
        action_type=ActionType.CREATE_FRAME_ORDER,
        sku=sku,
        lens_type=lens_type,
        profile_id=profile_id,
        refers_to_original_profile=refers_to_original,
        target_order_id=None,
        product_words=(),
    )


def warranty_slots(
    target_order_id: str | None = None, product_words: tuple[str, ...] = ()
) -> ActionSlots:
    return ActionSlots(
        action_type=ActionType.DISPATCH_WARRANTY_REPLACEMENT,
        sku=None,
        lens_type=None,
        profile_id=None,
        refers_to_original_profile=False,
        target_order_id=target_order_id,
        product_words=product_words,
    )


def resolve(
    slots_list: list[ActionSlots], snapshot: CustomerSnapshot = BEFORE_VISIT
) -> tuple[ActionRequest, ...]:
    traits = read_traits(snapshot)
    match resolve_actions(CUSTOMER_ID, slots_list, snapshot, traits, LIVE_TURNS, SESSION_ID):
        case Ok(value=actions):
            return actions
        case Err(error=error):
            raise AssertionError(error)


def test_a_copy_of_the_original_prescription_names_the_first_profile() -> None:
    """Q7: 'the original June 2024 Shibuya prescription' is the root of the profile chain."""
    [action] = resolve([create_slots(LensType.PRESCRIPTION, refers_to_original=True)])
    assert action.params == CreateFrameOrderParams(
        sku="AU2090T-1A", lens_type=LensType.PRESCRIPTION, optical_profile_id="RX-2024-01"
    )


def test_without_a_named_profile_the_newest_active_verified_profile_is_used() -> None:
    """DESIGN 3: after the eye test, RX-2026-01 is the profile in use (Q9, Q10)."""
    [action] = resolve([create_slots()], AFTER_VISIT)
    assert isinstance(action.params, CreateFrameOrderParams)
    assert action.params.optical_profile_id == "RX-2026-01"


def test_without_a_usable_profile_the_value_is_null() -> None:
    """DESIGN 3 and Q8: both 2024 profiles are invalid before the eye test, so there is none."""
    [action] = resolve([create_slots()])
    assert isinstance(action.params, CreateFrameOrderParams)
    assert action.params.optical_profile_id is None


def test_a_named_profile_id_is_kept_even_when_the_customer_does_not_own_it() -> None:
    """INV-2: the policy rules block it as not found. The resolution never replaces it."""
    [action] = resolve([create_slots(profile_id="RX-9999-99")])
    assert isinstance(action.params, CreateFrameOrderParams)
    assert action.params.optical_profile_id == "RX-9999-99"


def test_the_product_words_find_the_order_of_a_warranty_replacement() -> None:
    """Q7: 'John Dillinger Aviators' is the order ORD-5001 (or its replacement)."""
    [action] = resolve([warranty_slots(product_words=("John", "Dillinger", "Aviators"))])
    assert action.target_resource_id in {"ORD-5001", "ORD-5002"}
    assert action.params == DispatchWarrantyReplacementParams()


def test_an_order_id_of_the_request_is_kept_even_when_it_is_not_in_the_graph() -> None:
    """INV-2: another customer asks for ORD-5002. The rules answer RESOURCE_NOT_FOUND."""
    [action] = resolve([warranty_slots(target_order_id="ORD-5002")], snapshot_of_other())
    assert action.target_resource_id == "ORD-5002"


def snapshot_of_other() -> CustomerSnapshot:
    return CustomerSnapshot(customer_id="CUST-JP-2077", nodes={}, edges=())


def test_the_frame_of_the_live_session_fills_a_missing_sku() -> None:
    """'This frame': the session shows exactly one catalog record."""
    [action] = resolve([create_slots(sku=None)])
    assert isinstance(action.params, CreateFrameOrderParams)
    assert action.params.sku == "AU2090T-1A"


def test_a_missing_lens_type_is_an_error_that_names_the_slot() -> None:
    """The request does not say it, so code does not guess."""
    outcome = resolve_actions(
        CUSTOMER_ID, [create_slots(lens_type=None)], BEFORE_VISIT, (), (), None
    )
    assert outcome == Err(
        error=MissingSlot(action_type=ActionType.CREATE_FRAME_ORDER, slot_name="lens_type")
    )


def test_a_missing_sku_without_a_session_frame_is_an_error() -> None:
    outcome = resolve_actions(CUSTOMER_ID, [create_slots(sku=None)], BEFORE_VISIT, (), (), None)
    assert outcome == Err(
        error=MissingSlot(action_type=ActionType.CREATE_FRAME_ORDER, slot_name="sku")
    )


def test_the_idempotency_key_and_the_action_id_follow_the_brief_formula() -> None:
    """Brief 5.3: the key hashes customer, type, target, params and the session."""
    [action] = resolve([warranty_slots(target_order_id="ORD-5001")])
    expected = make_idempotency_key(
        customer_id=CUSTOMER_ID,
        action_type=ActionType.DISPATCH_WARRANTY_REPLACEMENT,
        target_resource_id="ORD-5001",
        params=DispatchWarrantyReplacementParams(),
        active_session_id=SESSION_ID,
    )
    assert action.idempotency_key == expected
    assert re.fullmatch(r"ACT-[0-9a-f]{12}", action.action_id)


def test_two_actions_of_one_request_get_two_ids() -> None:
    """Each action has its own key, so a replay of one does not replay the other."""
    first, second = resolve(
        [create_slots(), warranty_slots(product_words=("Aviators",))], AFTER_VISIT
    )
    assert first.action_id != second.action_id
    assert first.idempotency_key != second.idempotency_key
