# ======================================================================
# STUDY NOTES (local study branch only, not for main)
# ======================================================================
# WHAT: Lifecycle claims (subject, predicate, object, source_refs) as pure functions over the
#   visited subgraph: orders, returns, refunds, tickets, service visits, subscriptions,
#   memberships.
# WHY: Brief 5.4: claims carry the facts behind the answer; assertions run on claims, never on
#   prose. Same graph -> same claims on every run.
# FITS IN: query_service.assemble_claims.
# ======================================================================

"""Pure functions that derive claims from the visited subgraph (brief 5.5).

The state of an order is never stored. Each state is computed here from the nodes and edges that
the query visited. A claim never names a node outside that subgraph.
"""

from typing import assert_never

from customer360.domain.contract.query_result import Claim
from customer360.domain.vocabulary import (
    CancellationReason,
    EdgeRelation,
    NodeType,
    Predicate,
    RefundState,
    ReturnState,
    SubscriptionStatus,
)
from customer360.retrieval.snapshot import CustomerSnapshot, NodeView

type ClaimDraft = tuple[str, Predicate, str | int | bool | float, tuple[str, ...]]


def make_claim(draft: ClaimDraft) -> Claim:
    subject, predicate, claim_object, source_refs = draft
    return Claim(
        subject=subject,
        predicate=predicate,
        object=claim_object,
        source_refs=tuple(sorted(set(source_refs))),
    )


def order_claims(snapshot: CustomerSnapshot, order: NodeView) -> tuple[ClaimDraft, ...]:
    drafts: list[ClaimDraft] = []
    order_id = order.business_id
    fulfilment_state = order.text("fulfilment_state")
    if fulfilment_state is not None:
        drafts.append((order_id, Predicate.FULFILMENT_STATE, fulfilment_state, (order_id,)))
    drafts.extend(
        (order_id, Predicate.REPLACED_BY, replacement.business_id, (order_id,))
        for replacement in snapshot.outgoing(order_id, EdgeRelation.REPLACED_BY)
    )
    drafts.extend(
        (order_id, Predicate.PURCHASED_AT, store.business_id, (order_id,))
        for store in snapshot.outgoing(order_id, EdgeRelation.PURCHASED_AT)
    )
    drafts.extend(return_and_refund_claims(snapshot, order))
    benefit_type = order.text("benefit_type")
    if benefit_type is not None and snapshot.outgoing(order_id, EdgeRelation.REDEEMED_UNDER):
        drafts.append((order_id, Predicate.BENEFIT_REDEEMED, benefit_type, (order_id,)))
    drafts.extend(
        (order_id, Predicate.BENEFICIARY, family_member.business_id, (order_id,))
        for family_member in snapshot.outgoing(order_id, EdgeRelation.BENEFICIARY)
    )
    return tuple(drafts)


# NOTE: Separate state dimensions (brief 6.2): return state and refund state are computed
#   independently. RETURN_RECEIVED is never derived because no store-receipt event exists, so Q1
#   gets RETURN_APPROVED + physical_return_confirmed=false + REFUNDED.
def return_and_refund_claims(snapshot: CustomerSnapshot, order: NodeView) -> tuple[ClaimDraft, ...]:
    """RETURN_RECEIVED needs a store-receipt event. No such event exists, so it is never derived."""
    drafts: list[ClaimDraft] = []
    order_id = order.business_id
    return_tickets = snapshot.outgoing(order_id, EdgeRelation.RETURN_INITIATED)
    refund_events = snapshot.outgoing(order_id, EdgeRelation.REFUNDED_BY)
    if return_tickets:
        is_approved = any(ticket.flag("return_approved") for ticket in return_tickets)
        state = ReturnState.RETURN_APPROVED if is_approved else ReturnState.NONE
        ticket_ids = tuple(ticket.business_id for ticket in return_tickets)
        refund_ids = tuple(refund.business_id for refund in refund_events)
        drafts.append((order_id, Predicate.RETURN_STATE, state.value, ticket_ids))
        drafts.append(
            (order_id, Predicate.PHYSICAL_RETURN_CONFIRMED, False, refund_ids or ticket_ids)
        )
    if refund_events:
        refund_ids = tuple(refund.business_id for refund in refund_events)
        drafts.append((order_id, Predicate.REFUND_STATE, RefundState.REFUNDED.value, refund_ids))
        drafts.extend(
            (order_id, Predicate.REFUNDED_BY, refund.business_id, (refund.business_id,))
            for refund in refund_events
        )
    return tuple(drafts)


def ticket_claims(snapshot: CustomerSnapshot, ticket: NodeView) -> tuple[ClaimDraft, ...]:
    drafts: list[ClaimDraft] = []
    ticket_id = ticket.business_id
    for relation in (EdgeRelation.REPORTED_IN, EdgeRelation.RETURN_INITIATED):
        drafts.extend(
            (ticket_id, Predicate.CONCERNS_ORDER, order.business_id, (ticket_id, order.business_id))
            for order in snapshot.incoming(ticket_id, relation)
            if order.node_type == NodeType.ORDER
        )
    drafts.extend(
        (ticket_id, Predicate.RESOLVED_BY, order.business_id, (ticket_id, order.business_id))
        for order in snapshot.outgoing(ticket_id, EdgeRelation.RESOLVED_BY)
    )
    language = ticket.text("language")
    if language is not None:
        drafts.append((ticket_id, Predicate.LANGUAGE, language, (ticket_id,)))
    return tuple(drafts)


def service_visit_claims(snapshot: CustomerSnapshot, visit: NodeView) -> tuple[ClaimDraft, ...]:
    visit_id = visit.business_id
    drafts: list[ClaimDraft] = [
        (visit_id, Predicate.CONCERNS_ORDER, order.business_id, (visit_id, order.business_id))
        for order in snapshot.outgoing(visit_id, EdgeRelation.SERVICES)
    ]
    drafts.extend(
        (visit_id, Predicate.SERVICE_LOCATION, store.business_id, (visit_id,))
        for store in snapshot.outgoing(visit_id, EdgeRelation.SERVICED_AT)
    )
    return tuple(drafts)


def refund_event_claims(snapshot: CustomerSnapshot, refund: NodeView) -> tuple[ClaimDraft, ...]:
    refund_id = refund.business_id
    drafts: list[ClaimDraft] = []
    amount = refund.integer("amount_jpy")
    if amount is not None:
        drafts.append((refund_id, Predicate.REFUND_AMOUNT_JPY, amount, (refund_id,)))
    drafts.extend(
        (refund_id, Predicate.REFUND_CHARGED_AGAINST, order.business_id, (refund_id,))
        for order in snapshot.outgoing(refund_id, EdgeRelation.REFUND_CHARGED_AGAINST)
    )
    return tuple(drafts)


def subscription_claims(
    snapshot: CustomerSnapshot, subscription: NodeView
) -> tuple[ClaimDraft, ...]:
    subscription_id = subscription.business_id
    drafts: list[ClaimDraft] = [
        (subscription_id, Predicate.STARTED_BY, order.business_id, (subscription_id,))
        for order in snapshot.outgoing(subscription_id, EdgeRelation.STARTED_BY)
    ]
    cancellation_events = snapshot.outgoing(subscription_id, EdgeRelation.CANCELLED_BY)
    is_cancelled = any(
        event.text("new_status") == SubscriptionStatus.CANCELLED.value
        for event in cancellation_events
    )
    status = SubscriptionStatus.CANCELLED if is_cancelled else SubscriptionStatus.ACTIVE
    evidence = tuple(event.business_id for event in cancellation_events) or (subscription_id,)
    drafts.append((subscription_id, Predicate.SUBSCRIPTION_STATUS, status.value, evidence))
    drafts.extend(
        (subscription_id, Predicate.CANCELLED_BY, event.business_id, (event.business_id,))
        for event in cancellation_events
    )
    for ticket in snapshot.outgoing(subscription_id, EdgeRelation.CANCELLATION_REQUESTED_IN):
        ticket_id = ticket.business_id
        drafts.append(
            (subscription_id, Predicate.CANCELLATION_REQUESTED_IN, ticket_id, (ticket_id,))
        )
        if ticket.flag("cancellation_requested") and ticket.day("lasik_planned_on") is not None:
            reason = CancellationReason.PLANNED_LASIK.value
            drafts.append((subscription_id, Predicate.CANCELLATION_REASON, reason, (ticket_id,)))
    return tuple(drafts)


def membership_claims(snapshot: CustomerSnapshot, membership: NodeView) -> tuple[ClaimDraft, ...]:
    membership_id = membership.business_id
    drafts: list[ClaimDraft] = [
        (membership_id, Predicate.STARTED_BY, order.business_id, (membership_id, order.business_id))
        for order in snapshot.outgoing(membership_id, EdgeRelation.STARTED_BY)
    ]
    redeemed_orders = snapshot.incoming(membership_id, EdgeRelation.REDEEMED_UNDER)
    drafts.append(
        (
            membership_id,
            Predicate.BENEFIT_TRANSACTION_COUNT,
            len(redeemed_orders),
            tuple(order.business_id for order in redeemed_orders) or (membership_id,),
        )
    )
    return tuple(drafts)


# NOTE: Entry point: walks every node type in the visited snapshot and collects its claims.
def derive_lifecycle_claims(snapshot: CustomerSnapshot) -> tuple[Claim, ...]:
    """Claims about orders, tickets, visits, refunds, subscriptions and memberships."""
    drafts: list[ClaimDraft] = []
    for node in snapshot.nodes.values():
        match node.node_type:
            case NodeType.ORDER:
                drafts.extend(order_claims(snapshot, node))
            case NodeType.TICKET:
                drafts.extend(ticket_claims(snapshot, node))
            case NodeType.SERVICE_VISIT:
                drafts.extend(service_visit_claims(snapshot, node))
            case NodeType.REFUND_EVENT:
                drafts.extend(refund_event_claims(snapshot, node))
            case NodeType.SUBSCRIPTION:
                drafts.extend(subscription_claims(snapshot, node))
            case NodeType.MEMBERSHIP:
                drafts.extend(membership_claims(snapshot, node))
            case (
                NodeType.CUSTOMER
                | NodeType.FAMILY_MEMBER
                | NodeType.RETAIL_STORE
                | NodeType.PRODUCT_SKU
                | NodeType.OPTICAL_PROFILE
                | NodeType.SUBSCRIPTION_STATUS_EVENT
                | NodeType.CUSTOMER_TRAIT
            ):
                pass
            case _:
                assert_never(node.node_type)
    unique_drafts = {
        (subject, predicate, claim_object, tuple(sorted(set(source_refs))))
        for subject, predicate, claim_object, source_refs in drafts
    }
    return tuple(
        make_claim(draft)
        for draft in sorted(
            unique_drafts, key=lambda draft: (draft[0], draft[1].value, str(draft[2]))
        )
    )
