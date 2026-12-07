# ======================================================================
# STUDY NOTES (local study branch only, not for main)
# ======================================================================
# WHAT: Turns parser slots into ActionRequests with real business IDs and the brief 5.3 idempotency
#   key.
# WHY: 'The LLM reads, code decides': profile and target order come from the customer's own graph.
#   A foreign ID that the request writes is kept, so the rules can block it (RESOURCE_NOT_FOUND).
# FITS IN: guards/action_flow.py between parser and guard pipeline.
# ======================================================================

"""Resolve the slots of the parser into ActionRequest items with business IDs (DESIGN 3).

The parser reads the request. Code decides the profile and the order. If the request writes an ID
that this customer does not own, the ID stays in the action, and the policy rules block it.
"""

from collections.abc import Sequence
from typing import assert_never

from customer360.domain.action_slots import ActionSlots
from customer360.domain.contract.actions import (
    ActionParams,
    ActionRequest,
    CreateFrameOrderParams,
    DispatchWarrantyReplacementParams,
)
from customer360.domain.contract.base import ContractModel
from customer360.domain.contract.traits import TraitRecord
from customer360.domain.query_plan import QueryPlan
from customer360.domain.result import Err, Ok, Result
from customer360.domain.session import SessionTurn
from customer360.domain.vocabulary import (
    ActionType,
    EdgeRelation,
    NodeType,
    QueryIntent,
    RxStatus,
)
from customer360.executor.idempotency import make_idempotency_key
from customer360.retrieval.rx_status import choose_rx_status, find_lasik_date
from customer360.retrieval.snapshot import CustomerSnapshot, NodeView
from customer360.retrieval.traversal import find_named_anchors

ACTION_ID_LENGTH = 12


class MissingSlot(ContractModel):
    """The request does not say something that the action needs."""

    action_type: ActionType
    slot_name: str


def issue_time_of(profile: NodeView) -> float:
    issued_at = profile.moment("observed_at")
    return issued_at.timestamp() if issued_at is not None else 0.0


# NOTE: Order of choice: profile ID named in the request, else the ORIGINAL profile if asked (Q7 ->
#   RX-2024-01, which the rules then block), else the newest ACTIVE verified profile.
def choose_profile(
    snapshot: CustomerSnapshot, traits: Sequence[TraitRecord], slots: ActionSlots
) -> str | None:
    """A named profile, else the original one if asked, else the newest ACTIVE verified one."""
    if slots.profile_id is not None:
        return slots.profile_id
    profiles = snapshot.nodes_of_type(NodeType.OPTICAL_PROFILE)
    if slots.refers_to_original_profile:
        roots = [
            profile
            for profile in profiles
            if not snapshot.incoming(profile.business_id, EdgeRelation.SUPERSEDED_BY)
        ]
        return min(roots, key=issue_time_of).business_id if roots else None
    lasik_date = find_lasik_date(snapshot, traits)
    usable = [
        profile
        for profile in profiles
        if choose_rx_status(snapshot, profile, lasik_date) == RxStatus.ACTIVE
        and snapshot.outgoing(profile.business_id, EdgeRelation.VERIFIED_BY)
    ]
    return max(usable, key=issue_time_of).business_id if usable else None


# NOTE: Named order ID, else the order whose description best matches the product words (same
#   scorer as traversal).
def choose_target_order(snapshot: CustomerSnapshot, slots: ActionSlots) -> str | None:
    if slots.target_order_id is not None:
        return slots.target_order_id
    plan = QueryPlan(
        intents=(QueryIntent.ORDER_LIFECYCLE,),
        mentioned_ids=(),
        product_words=slots.product_words,
    )
    anchors = find_named_anchors(snapshot, QueryIntent.ORDER_LIFECYCLE, plan)
    # ISSUE: On a tie of product-word scores it takes the first by sorted ID instead of returning
    #   MissingSlot. Entity resolution refuses ties; this does not. IMPROVE: treat a tie as
    #   MissingSlot -> NEEDS_HUMAN_APPROVAL.
    return anchors[0] if anchors else None


# NOTE: SKU from the live session only if exactly one frame is shown; otherwise the slot is
#   missing.
def find_session_sku(session_turns: Sequence[SessionTurn]) -> str | None:
    """The frame of the live session, when the session shows exactly one."""
    skus = {entry.sku for turn in session_turns for entry in turn.catalog_records}
    return next(iter(skus)) if len(skus) == 1 else None


def resolve_action(
    customer_id: str,
    slots: ActionSlots,
    snapshot: CustomerSnapshot,
    traits: Sequence[TraitRecord],
    session_turns: Sequence[SessionTurn],
    active_session_id: str | None,
) -> Result[ActionRequest, MissingSlot]:
    target_resource_id: str | None = None
    params: ActionParams
    match slots.action_type:
        case ActionType.CREATE_FRAME_ORDER:
            sku = slots.sku or find_session_sku(session_turns)
            if sku is None:
                return Err(error=MissingSlot(action_type=slots.action_type, slot_name="sku"))
            if slots.lens_type is None:
                return Err(error=MissingSlot(action_type=slots.action_type, slot_name="lens_type"))
            params = CreateFrameOrderParams(
                sku=sku,
                lens_type=slots.lens_type,
                optical_profile_id=choose_profile(snapshot, traits, slots),
            )
        case ActionType.DISPATCH_WARRANTY_REPLACEMENT:
            target_resource_id = choose_target_order(snapshot, slots)
            if target_resource_id is None:
                return Err(error=MissingSlot(action_type=slots.action_type, slot_name="order"))
            params = DispatchWarrantyReplacementParams()
        case _:
            assert_never(slots.action_type)
    idempotency_key = make_idempotency_key(
        customer_id=customer_id,
        action_type=slots.action_type,
        target_resource_id=target_resource_id,
        params=params,
        active_session_id=active_session_id,
    )
    return Ok(
        value=ActionRequest(
            # NOTE: action_id derives from the key, so a replay gets the same action_id (INV-6).
            action_id=f"ACT-{idempotency_key[:ACTION_ID_LENGTH]}",
            action_type=slots.action_type,
            customer_id=customer_id,
            target_resource_id=target_resource_id,
            params=params,
            idempotency_key=idempotency_key,
        )
    )


def resolve_actions(
    customer_id: str,
    slots_list: Sequence[ActionSlots],
    snapshot: CustomerSnapshot,
    traits: Sequence[TraitRecord],
    session_turns: Sequence[SessionTurn],
    active_session_id: str | None,
) -> Result[tuple[ActionRequest, ...], MissingSlot]:
    actions: list[ActionRequest] = []
    for slots in slots_list:
        outcome = resolve_action(
            customer_id, slots, snapshot, traits, session_turns, active_session_id
        )
        match outcome:
            case Ok(value=action):
                actions.append(action)
            case Err(error=error):
                return Err(error=error)
            case _:
                assert_never(outcome)
    return Ok(value=tuple(actions))
