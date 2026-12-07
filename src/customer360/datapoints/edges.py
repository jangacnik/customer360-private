# ======================================================================
# STUDY NOTES (local study branch only, not for main)
# ======================================================================
# WHAT: EDGE_SPECS: the allowlist of (source type, relation, target type). DESIGN.md section 2.
# FITS IN: ingestion/event_mapping.attach_links asserts every edge against it;
#   retrieval/snapshot.py ignores relations outside EdgeRelation.
# ======================================================================

"""The edge table of DESIGN.md section 2: relation, source type, target type."""

from customer360.datapoints.base import CustomerScopedDataPoint
from customer360.datapoints.entities import (
    Customer,
    FamilyMember,
    Membership,
    OpticalProfile,
    Order,
    ProductSku,
    RetailStore,
    ServiceVisit,
    Subscription,
    Ticket,
)
from customer360.datapoints.events import RefundEvent, SubscriptionStatusEvent
from customer360.datapoints.trait import CustomerTrait
from customer360.domain.contract.base import ContractModel
from customer360.domain.vocabulary import EdgeRelation


class EdgeSpec(ContractModel):
    """The edge field of the source class is named like the relation, in lower case."""

    relation: EdgeRelation
    source_type: type[CustomerScopedDataPoint]
    target_type: type[CustomerScopedDataPoint]


EDGE_SPECS: tuple[EdgeSpec, ...] = (
    EdgeSpec(relation=EdgeRelation.PLACED, source_type=Customer, target_type=Order),
    EdgeSpec(relation=EdgeRelation.PURCHASED_AT, source_type=Order, target_type=RetailStore),
    EdgeSpec(relation=EdgeRelation.REPORTED_IN, source_type=Order, target_type=Ticket),
    EdgeSpec(relation=EdgeRelation.REPORTED_IN, source_type=Subscription, target_type=Ticket),
    EdgeSpec(relation=EdgeRelation.SERVICED_AT, source_type=ServiceVisit, target_type=RetailStore),
    EdgeSpec(relation=EdgeRelation.SERVICES, source_type=ServiceVisit, target_type=Order),
    EdgeSpec(relation=EdgeRelation.REPLACED_BY, source_type=Order, target_type=Order),
    EdgeSpec(relation=EdgeRelation.RETURN_INITIATED, source_type=Order, target_type=Ticket),
    EdgeSpec(relation=EdgeRelation.REFUNDED_BY, source_type=Order, target_type=RefundEvent),
    EdgeSpec(
        relation=EdgeRelation.REFUND_CHARGED_AGAINST, source_type=RefundEvent, target_type=Order
    ),
    EdgeSpec(relation=EdgeRelation.RESOLVED_BY, source_type=Ticket, target_type=Order),
    EdgeSpec(relation=EdgeRelation.STARTED_BY, source_type=Subscription, target_type=Order),
    EdgeSpec(relation=EdgeRelation.STARTED_BY, source_type=Membership, target_type=Order),
    EdgeSpec(
        relation=EdgeRelation.CANCELLED_BY,
        source_type=Subscription,
        target_type=SubscriptionStatusEvent,
    ),
    EdgeSpec(
        relation=EdgeRelation.CANCELLATION_REQUESTED_IN,
        source_type=Subscription,
        target_type=Ticket,
    ),
    EdgeSpec(relation=EdgeRelation.REDEEMED_UNDER, source_type=Order, target_type=Membership),
    EdgeSpec(relation=EdgeRelation.BENEFICIARY, source_type=Order, target_type=FamilyMember),
    EdgeSpec(relation=EdgeRelation.USES_PROFILE, source_type=Order, target_type=OpticalProfile),
    EdgeSpec(
        relation=EdgeRelation.SUPERSEDED_BY, source_type=OpticalProfile, target_type=OpticalProfile
    ),
    EdgeSpec(
        relation=EdgeRelation.VERIFIED_BY, source_type=OpticalProfile, target_type=ServiceVisit
    ),
    EdgeSpec(relation=EdgeRelation.FIT_CHECKED, source_type=ServiceVisit, target_type=ProductSku),
    EdgeSpec(relation=EdgeRelation.HAS_TRAIT, source_type=Customer, target_type=CustomerTrait),
)
