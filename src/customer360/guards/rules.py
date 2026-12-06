"""Deterministic policy rules (brief 6.5, DESIGN 3). Pure functions over the customer snapshot."""

import calendar
from collections.abc import Sequence
from datetime import datetime
from typing import assert_never

from customer360.domain.catalog import CatalogEntry
from customer360.domain.contract.actions import (
    ActionRequest,
    CreateFrameOrderParams,
    DispatchWarrantyReplacementParams,
)
from customer360.domain.contract.base import ContractModel
from customer360.domain.contract.traits import TraitRecord
from customer360.domain.vocabulary import (
    ApprovalCode,
    EdgeRelation,
    LensType,
    NodeType,
    RxStatus,
    SourceType,
    TraitCategory,
    TraitKey,
    ViolationCode,
)
from customer360.retrieval.product_matching import match_sku_against_traits
from customer360.retrieval.rx_status import choose_rx_status, find_lasik_date
from customer360.retrieval.snapshot import CustomerSnapshot, NodeView

WARRANTY_MONTHS = 12
MONTHS_PER_YEAR = 12


class RuleFindings(ContractModel):
    violations: tuple[ViolationCode, ...]
    approvals: tuple[ApprovalCode, ...]


def add_calendar_months(start: datetime, months: int) -> datetime:
    month_index = start.year * MONTHS_PER_YEAR + (start.month - 1) + months
    year, month_zero_based = divmod(month_index, MONTHS_PER_YEAR)
    month = month_zero_based + 1
    last_day_of_month = calendar.monthrange(year, month)[1]
    return start.replace(year=year, month=month, day=min(start.day, last_day_of_month))


def find_replacement_chain(snapshot: CustomerSnapshot, order_id: str) -> tuple[NodeView, ...]:
    """All orders that are linked to this order by REPLACED_BY, in either direction."""
    chain_ids = {order_id}
    waiting = [order_id]
    while waiting:
        current = waiting.pop()
        linked = (
            *snapshot.outgoing(current, EdgeRelation.REPLACED_BY),
            *snapshot.incoming(current, EdgeRelation.REPLACED_BY),
        )
        for order in linked:
            if order.business_id not in chain_ids:
                chain_ids.add(order.business_id)
                waiting.append(order.business_id)
    return tuple(snapshot.nodes[chain_id] for chain_id in sorted(chain_ids))


def check_warranty_replacement(
    snapshot: CustomerSnapshot, action: ActionRequest, now: datetime
) -> RuleFindings:
    target = snapshot.nodes.get(action.target_resource_id or "")
    if target is None or target.node_type != NodeType.ORDER:
        return RuleFindings(violations=(ViolationCode.RESOURCE_NOT_FOUND,), approvals=())
    chain = find_replacement_chain(snapshot, target.business_id)
    violations: list[ViolationCode] = []
    if any(snapshot.outgoing(order.business_id, EdgeRelation.REFUNDED_BY) for order in chain):
        violations.append(ViolationCode.REFUNDED_ITEM_WARRANTY_CLAIM)
    ordered_at = [moment for order in chain if (moment := order.moment("observed_at"))]
    if ordered_at and now > add_calendar_months(min(ordered_at), WARRANTY_MONTHS):
        violations.append(ViolationCode.WARRANTY_EXPIRED)
    return RuleFindings(violations=tuple(violations), approvals=())


def is_corrected_by_service_visit(snapshot: CustomerSnapshot, profile_id: str) -> bool:
    return any(
        snapshot.outgoing(newer.business_id, EdgeRelation.VERIFIED_BY)
        for newer in snapshot.outgoing(profile_id, EdgeRelation.SUPERSEDED_BY)
    )


def find_unverified_clinical_basis(
    snapshot: CustomerSnapshot,
    traits: Sequence[TraitRecord],
    profile_id: str | None,
    lens_type: LensType,
) -> bool:
    """A prescription lens or a reported post-LASIK fact needs a profile that a visit verified."""
    relies_on_reported_fact = lens_type == LensType.PRESCRIPTION or any(
        trait.trait_key == TraitKey.POST_LASIK_DISTANCE_PLANO.value
        and trait.source_type == SourceType.USER_REPORTED
        for trait in traits
    )
    is_verified = profile_id is not None and bool(
        snapshot.outgoing(profile_id, EdgeRelation.VERIFIED_BY)
    )
    return relies_on_reported_fact and not is_verified


def find_unverified_fit_constraint(
    snapshot: CustomerSnapshot, traits: Sequence[TraitRecord], sku: str
) -> bool:
    """A health trait about an attribute that the catalog leaves open needs a staff fit check."""
    health_traits = [
        trait for trait in traits if trait.category == TraitCategory.HEALTH_SENSITIVITY
    ]
    open_attributes = match_sku_against_traits(CatalogEntry(sku=sku), health_traits).unverified
    return bool(open_attributes) and not snapshot.incoming(sku, EdgeRelation.FIT_CHECKED)


def check_frame_order(
    snapshot: CustomerSnapshot,
    traits: Sequence[TraitRecord],
    params: CreateFrameOrderParams,
) -> RuleFindings:
    violations: list[ViolationCode] = []
    profile_id = params.optical_profile_id
    if profile_id is not None:
        profile = snapshot.nodes.get(profile_id)
        if profile is None or profile.node_type != NodeType.OPTICAL_PROFILE:
            return RuleFindings(violations=(ViolationCode.RESOURCE_NOT_FOUND,), approvals=())
        lasik_date = find_lasik_date(snapshot, traits)
        if choose_rx_status(snapshot, profile, lasik_date) != RxStatus.ACTIVE:
            violations.append(ViolationCode.SUPERSEDED_POST_LASIK_RX)
        if is_corrected_by_service_visit(snapshot, profile_id):
            violations.append(ViolationCode.STALE_OPTICAL_PD)
    approvals: list[ApprovalCode] = []
    if find_unverified_clinical_basis(snapshot, traits, profile_id, params.lens_type):
        approvals.append(ApprovalCode.UNVERIFIED_CLINICAL_BASIS)
    if find_unverified_fit_constraint(snapshot, traits, params.sku):
        approvals.append(ApprovalCode.UNVERIFIED_FIT_HEALTH_CONSTRAINT)
    return RuleFindings(violations=tuple(violations), approvals=tuple(approvals))


def evaluate_rules(
    snapshot: CustomerSnapshot,
    traits: Sequence[TraitRecord],
    action: ActionRequest,
    now: datetime,
) -> RuleFindings:
    match action.params:
        case CreateFrameOrderParams() as params:
            return check_frame_order(snapshot, traits, params)
        case DispatchWarrantyReplacementParams():
            return check_warranty_replacement(snapshot, action, now)
        case _:
            assert_never(action.params)
