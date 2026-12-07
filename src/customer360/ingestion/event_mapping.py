# ======================================================================
# STUDY NOTES (local study branch only, not for main)
# ======================================================================
# WHAT: Maps typed records + read facts + resolutions to Cognee DataPoints and typed edges.
# WHY: Brief 6.1: typed nodes and named edges, never generic Entity / RELATED_TO. Brief 6.2:
#   separate state dimensions, append-only.
# HOW: each record 'contributes' node drafts and link drafts; drafts are merged by business ID,
#   instantiated, then edges are attached in a second pass (the graph has cycles).
# FITS IN: ingestion_service.ingest_event and store_traits.
# ISSUE: It rebuilds the WHOLE customer graph on every ingest (O(n) per call, O(n^2) per run). Fine
#   for 24 records; a real service would map one record at a time.
# ======================================================================

"""Map typed records, read facts and resolutions to DataPoints and edges (DESIGN section 2).

A system record can set any state. A chat sets only a return approval, a cancellation request,
its language and a LASIK date. The mapping builds the whole graph of one customer from the
records so far, so a re-ingest gives the same nodes and the same edges.
"""

import json
from collections.abc import Iterable, Mapping, Sequence
from datetime import date, datetime
from typing import assert_never, cast

from cognee.infrastructure.engine import DataPoint, Edge
from pydantic import TypeAdapter

from customer360.adapters.validation import validate_data
from customer360.datapoints.base import CustomerScopedDataPoint
from customer360.datapoints.edges import EDGE_SPECS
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
from customer360.domain.catalog import CatalogEntry
from customer360.domain.contract.base import ContractModel
from customer360.domain.contract.traits import TraitRecord
from customer360.domain.read_facts import ReadFacts
from customer360.domain.records import (
    ChatTranscriptRecord,
    CustomerProfileRecord,
    OrderRecord,
    RefundEventRecord,
    ServiceLogRecord,
    SourceRecord,
    StorePurchaseRecord,
    SubscriptionStatusEventRecord,
    SystemEventRecord,
)
from customer360.domain.result import Err, Ok, Result
from customer360.domain.time_reference import resolve_time_reference
from customer360.domain.vocabulary import EdgeRelation, SubscriptionStatus

# NOTE: The edge table of DESIGN.md section 2. attach_links refuses any edge not in it (a bug
#   raises).
ALLOWED_LINKS = frozenset(
    (spec.source_type, spec.relation, spec.target_type) for spec in EDGE_SPECS
)


class IngestedRecord(ContractModel):
    record: SourceRecord
    facts: ReadFacts
    recorded_at: datetime


class NodeDraft(ContractModel):
    node_type: type[CustomerScopedDataPoint]
    business_id: str
    observed_at: datetime
    recorded_at: datetime
    attributes: Mapping[str, object]


class LinkDraft(ContractModel):
    relation: EdgeRelation
    source_id: str
    target_id: str


class Contribution(ContractModel):
    nodes: tuple[NodeDraft, ...] = ()
    links: tuple[LinkDraft, ...] = ()


class GraphBuild(ContractModel):
    nodes: tuple[CustomerScopedDataPoint, ...]
    skipped_links: tuple[str, ...]


class MixedCustomers(ContractModel):
    pass


class MissingCustomerProfile(ContractModel):
    pass


class ConflictingNodeType(ContractModel):
    business_id: str


class InvalidNode(ContractModel):
    business_id: str
    problems: str


type MappingError = MixedCustomers | MissingCustomerProfile | ConflictingNodeType | InvalidNode


def combine(*contributions: Contribution) -> Contribution:
    return Contribution(
        nodes=tuple(node for item in contributions for node in item.nodes),
        links=tuple(link for item in contributions for link in item.links),
    )


def make_node(
    node_type: type[CustomerScopedDataPoint],
    business_id: str,
    ingested: IngestedRecord,
    **attributes: object,
) -> NodeDraft:
    return NodeDraft(
        node_type=node_type,
        business_id=business_id,
        observed_at=ingested.record.observed_at,
        recorded_at=ingested.recorded_at,
        attributes=attributes,
    )


def make_link(relation: EdgeRelation, source_id: str, target_id: str) -> LinkDraft:
    return LinkDraft(relation=relation, source_id=source_id, target_id=target_id)


def catalog_attributes(entry: CatalogEntry | None) -> Mapping[str, object]:
    return {} if entry is None else entry.model_dump(exclude={"sku"})


def lasik_planned_on(facts: ReadFacts, observed_at: datetime) -> date | None:
    if facts.lasik_reference is None:
        return None
    return resolve_time_reference(facts.lasik_reference, observed_at.date()).start


def subscription_mention(ingested: IngestedRecord, subscription_id: str | None) -> Contribution:
    if subscription_id is None:
        return Contribution()
    return Contribution(nodes=(make_node(Subscription, subscription_id, ingested),))


def family_member_mention(
    ingested: IngestedRecord,
    beneficiary_id: str | None,
    beneficiary_name: str | None,
    beneficiary_relation: str | None,
) -> Contribution:
    if beneficiary_id is None:
        return Contribution()
    family_member = make_node(
        FamilyMember, beneficiary_id, ingested, name=beneficiary_name, relation=beneficiary_relation
    )
    return Contribution(nodes=(family_member,))


def membership_of_order(
    ingested: IngestedRecord,
    order_id: str,
    membership_id: str | None,
    beneficiary_id: str | None,
    starts_membership: bool,
) -> Contribution:
    """A beneficiary means a benefit was redeemed. An order without one starts the membership."""
    if membership_id is None:
        return Contribution()
    membership = Contribution(nodes=(make_node(Membership, membership_id, ingested),))
    if beneficiary_id is not None:
        redeemed = (
            make_link(EdgeRelation.REDEEMED_UNDER, order_id, membership_id),
            make_link(EdgeRelation.BENEFICIARY, order_id, beneficiary_id),
        )
        return combine(membership, Contribution(links=redeemed))
    if starts_membership:
        started = make_link(EdgeRelation.STARTED_BY, membership_id, order_id)
        return combine(membership, Contribution(links=(started,)))
    return membership


def contribute_profile(ingested: IngestedRecord, record: CustomerProfileRecord) -> Contribution:
    customer = make_node(
        Customer,
        record.customer_id,
        ingested,
        name=record.name,
        city=record.city,
        occupation=record.occupation,
        phone_token=record.phone_token,
        email_token=record.email_token,
    )
    return Contribution(nodes=(customer,))


def contribute_order(ingested: IngestedRecord, record: OrderRecord) -> Contribution:
    facts = ingested.facts
    order = make_node(
        Order,
        record.id,
        ingested,
        channel=record.channel,
        description=record.details,
        amount_jpy=facts.amount_jpy,
        fulfilment_state=facts.fulfilment_state,
        benefit_type=record.benefit_type,
    )
    placed = Contribution(
        nodes=(order,), links=(make_link(EdgeRelation.PLACED, record.customer_id, record.id),)
    )
    started_subscription = Contribution()
    if record.subscription_id is not None:
        started = make_link(EdgeRelation.STARTED_BY, record.subscription_id, record.id)
        started_subscription = combine(
            subscription_mention(ingested, record.subscription_id), Contribution(links=(started,))
        )
    return combine(
        placed,
        started_subscription,
        membership_of_order(
            ingested, record.id, record.membership_id, record.beneficiary_id, starts_membership=True
        ),
        family_member_mention(
            ingested, record.beneficiary_id, record.beneficiary_name, record.beneficiary_relation
        ),
    )


def contribute_store_purchase(
    ingested: IngestedRecord, record: StorePurchaseRecord
) -> Contribution:
    facts = ingested.facts
    order = make_node(
        Order,
        record.id,
        ingested,
        description=record.details,
        amount_jpy=facts.amount_jpy,
        fulfilment_state=facts.fulfilment_state,
    )
    purchase_contribution = Contribution(
        nodes=(order,), links=(make_link(EdgeRelation.PLACED, record.customer_id, record.id),)
    )
    if record.location is not None:
        store = Contribution(
            nodes=(make_node(RetailStore, record.location, ingested),),
            links=(make_link(EdgeRelation.PURCHASED_AT, record.id, record.location),),
        )
        purchase_contribution = combine(purchase_contribution, store)
    if record.optical_profile_id is not None:
        profile = Contribution(
            nodes=(
                make_node(OpticalProfile, record.optical_profile_id, ingested, pd_mm=facts.pd_mm),
            ),
            links=(make_link(EdgeRelation.USES_PROFILE, record.id, record.optical_profile_id),),
        )
        purchase_contribution = combine(purchase_contribution, profile)
    return purchase_contribution


def contribute_system_event(ingested: IngestedRecord, record: SystemEventRecord) -> Contribution:
    facts = ingested.facts
    order = make_node(
        Order,
        record.id,
        ingested,
        description=record.details,
        amount_jpy=facts.amount_jpy,
        fulfilment_state=facts.fulfilment_state,
        benefit_type=record.benefit_type,
    )
    links = [make_link(EdgeRelation.PLACED, record.customer_id, record.id)]
    if record.replaces_order_id is not None:
        links.append(make_link(EdgeRelation.REPLACED_BY, record.replaces_order_id, record.id))
    if record.ticket_id is not None:
        links.append(make_link(EdgeRelation.RESOLVED_BY, record.ticket_id, record.id))
        if record.replaces_order_id is not None:
            links.append(
                make_link(EdgeRelation.REPORTED_IN, record.replaces_order_id, record.ticket_id)
            )
        elif record.subscription_id is not None:
            links.append(
                make_link(EdgeRelation.REPORTED_IN, record.subscription_id, record.ticket_id)
            )
    return combine(
        Contribution(nodes=(order,), links=tuple(links)),
        subscription_mention(ingested, record.subscription_id),
        membership_of_order(
            ingested,
            record.id,
            record.membership_id,
            record.beneficiary_id,
            starts_membership=False,
        ),
        family_member_mention(ingested, record.beneficiary_id, None, None),
    )


# NOTE: A chat can only set weak facts: return approval, cancellation request, language, LASIK
#   date. RETURN_INITIATED vs REPORTED_IN depends on return_approved.
def contribute_chat(
    ingested: IngestedRecord, record: ChatTranscriptRecord, order_by_chat_id: Mapping[str, str]
) -> Contribution:
    facts = ingested.facts
    ticket = make_node(
        Ticket,
        record.id,
        ingested,
        language=facts.language,
        return_approved=facts.return_approved,
        cancellation_requested=facts.cancellation_requested,
        lasik_planned_on=lasik_planned_on(facts, record.observed_at),
    )
    links: list[LinkDraft] = []
    order_id = order_by_chat_id.get(record.id)
    if order_id is not None:
        relation = (
            EdgeRelation.RETURN_INITIATED if facts.return_approved else EdgeRelation.REPORTED_IN
        )
        links.append(make_link(relation, order_id, record.id))
    if record.subscription_id is not None:
        links.append(make_link(EdgeRelation.REPORTED_IN, record.subscription_id, record.id))
        if facts.cancellation_requested:
            links.append(
                make_link(EdgeRelation.CANCELLATION_REQUESTED_IN, record.subscription_id, record.id)
            )
    membership_nodes = (
        ()
        if record.membership_id is None
        else (make_node(Membership, record.membership_id, ingested),)
    )
    return combine(
        Contribution(nodes=(ticket, *membership_nodes), links=tuple(links)),
        subscription_mention(ingested, record.subscription_id),
        family_member_mention(
            ingested, record.beneficiary_id, record.beneficiary_name, record.beneficiary_relation
        ),
    )


# NOTE: A service log is a system record. It can create a verified profile (VERIFIED_BY), supersede
#   an old one (SUPERSEDED_BY) and record a fit check (FIT_CHECKED). SVC-610 uses all three.
def contribute_service_log(
    ingested: IngestedRecord, record: ServiceLogRecord, catalog: Mapping[str, CatalogEntry]
) -> Contribution:
    nodes = [make_node(ServiceVisit, record.id, ingested)]
    links: list[LinkDraft] = []
    if record.location is not None:
        nodes.append(make_node(RetailStore, record.location, ingested))
        links.append(make_link(EdgeRelation.SERVICED_AT, record.id, record.location))
    if record.order_id is not None:
        links.append(make_link(EdgeRelation.SERVICES, record.id, record.order_id))
    if record.sku is not None:
        sku_attributes = catalog_attributes(catalog.get(record.sku))
        nodes.append(make_node(ProductSku, record.sku, ingested, **sku_attributes))
        links.append(make_link(EdgeRelation.FIT_CHECKED, record.id, record.sku))
    if record.new_optical_profile_id is not None:
        new_profile = make_node(
            OpticalProfile, record.new_optical_profile_id, ingested, pd_mm=ingested.facts.pd_mm
        )
        nodes.append(new_profile)
        links.append(make_link(EdgeRelation.VERIFIED_BY, record.new_optical_profile_id, record.id))
        if record.supersedes_optical_profile_id is not None:
            nodes.append(make_node(OpticalProfile, record.supersedes_optical_profile_id, ingested))
            links.append(
                make_link(
                    EdgeRelation.SUPERSEDED_BY,
                    record.supersedes_optical_profile_id,
                    record.new_optical_profile_id,
                )
            )
    return Contribution(nodes=tuple(nodes), links=tuple(links))


# NOTE: REFUNDED_BY goes to the returned order (from the return ticket, ORD-5002).
#   REFUND_CHARGED_AGAINST goes to the paid order (ORD-5001). Q1 checks both.
def contribute_refund(
    ingested: IngestedRecord, record: RefundEventRecord, order_by_chat_id: Mapping[str, str]
) -> Contribution:
    """The returned order comes from the return ticket. If there is none, use the payer."""
    returned_order_id = order_by_chat_id.get(
        record.return_ticket_id, record.original_payment_order_id
    )
    refund = make_node(RefundEvent, record.id, ingested, amount_jpy=ingested.facts.amount_jpy)
    links = (
        make_link(EdgeRelation.REFUND_CHARGED_AGAINST, record.id, record.original_payment_order_id),
        make_link(EdgeRelation.REFUNDED_BY, returned_order_id, record.id),
    )
    return Contribution(nodes=(refund,), links=links)


def contribute_status_event(
    ingested: IngestedRecord, record: SubscriptionStatusEventRecord
) -> Contribution:
    status_event = make_node(
        SubscriptionStatusEvent, record.id, ingested, new_status=ingested.facts.subscription_status
    )
    contribution = combine(
        Contribution(nodes=(status_event,)), subscription_mention(ingested, record.subscription_id)
    )
    if ingested.facts.subscription_status == SubscriptionStatus.CANCELLED:
        cancelled = make_link(EdgeRelation.CANCELLED_BY, record.subscription_id, record.id)
        return combine(contribution, Contribution(links=(cancelled,)))
    return contribution


# NOTE: Distilled traits become CustomerTrait nodes with a HAS_TRAIT edge. Provenance is stored on
#   the node.
def contribute_trait(trait: TraitRecord) -> Contribution:
    """A distilled trait is a node of its customer. The node keeps the provenance of the trait."""
    node = NodeDraft(
        node_type=CustomerTrait,
        business_id=trait.trait_id,
        observed_at=trait.observed_at,
        recorded_at=trait.recorded_at,
        attributes={
            "trait_key": trait.trait_key,
            "category": trait.category,
            "status": trait.status,
            "value_json": json.dumps(dict(trait.value), sort_keys=True, ensure_ascii=False),
            "source_type": trait.source_type,
            "speaker": trait.speaker,
            "source_ref": trait.source_ref,
        },
    )
    link = make_link(EdgeRelation.HAS_TRAIT, trait.customer_id, trait.trait_id)
    return Contribution(nodes=(node,), links=(link,))


def contribute(
    ingested: IngestedRecord,
    order_by_chat_id: Mapping[str, str],
    catalog: Mapping[str, CatalogEntry],
) -> Contribution:
    record = ingested.record
    match record:
        case CustomerProfileRecord():
            return contribute_profile(ingested, record)
        case OrderRecord():
            return contribute_order(ingested, record)
        case StorePurchaseRecord():
            return contribute_store_purchase(ingested, record)
        case SystemEventRecord():
            return contribute_system_event(ingested, record)
        case ChatTranscriptRecord():
            return contribute_chat(ingested, record, order_by_chat_id)
        case ServiceLogRecord():
            return contribute_service_log(ingested, record, catalog)
        case RefundEventRecord():
            return contribute_refund(ingested, record, order_by_chat_id)
        case SubscriptionStatusEventRecord():
            return contribute_status_event(ingested, record)
        case _:
            assert_never(record)


def find_orders_of_chats(
    ingested: Sequence[IngestedRecord], resolutions: Mapping[str, str]
) -> Mapping[str, str]:
    """The order of a chat: the one that it names, else the one that its text resolved to."""
    order_by_chat_id = dict(resolutions)
    for item in ingested:
        match item.record:
            case ChatTranscriptRecord(order_id=str() as order_id):
                order_by_chat_id[item.record.id] = order_id
            case _:
                pass
    return order_by_chat_id


# NOTE: Several records can mention the same node (e.g. a store). Earliest times win; a known value
#   beats None.
def merge_node_drafts(
    drafts: Iterable[NodeDraft],
) -> Result[Mapping[str, NodeDraft], ConflictingNodeType]:
    """Several records can mention one node. The earliest times win; a known value beats None."""
    merged: dict[str, NodeDraft] = {}
    for draft in drafts:
        known = merged.get(draft.business_id)
        if known is None:
            merged[draft.business_id] = draft
            continue
        if known.node_type is not draft.node_type:
            return Err(error=ConflictingNodeType(business_id=draft.business_id))
        known_values = {
            name: value for name, value in draft.attributes.items() if value is not None
        }
        merged[draft.business_id] = NodeDraft(
            node_type=known.node_type,
            business_id=known.business_id,
            observed_at=min(known.observed_at, draft.observed_at),
            recorded_at=min(known.recorded_at, draft.recorded_at),
            attributes={**known.attributes, **known_values},
        )
    return Ok(value=merged)


def instantiate_node(
    draft: NodeDraft, customer_id: str
) -> Result[CustomerScopedDataPoint, InvalidNode]:
    payload = {
        "business_id": draft.business_id,
        "customer_id": customer_id,
        "observed_at": draft.observed_at,
        "recorded_at": draft.recorded_at,
        **draft.attributes,
    }
    match validate_data(TypeAdapter(draft.node_type), payload):
        case Ok(value=node):
            return Ok(value=node)
        case Err(error=problems):
            return Err(error=InvalidNode(business_id=draft.business_id, problems=problems.summary))


def instantiate_nodes(
    drafts: Mapping[str, NodeDraft], customer_id: str
) -> Result[Mapping[str, CustomerScopedDataPoint], InvalidNode]:
    nodes: dict[str, CustomerScopedDataPoint] = {}
    for business_id in sorted(drafts):
        match instantiate_node(drafts[business_id], customer_id):
            case Ok(value=node):
                nodes[business_id] = node
            case Err(error=error):
                return Err(error=error)
    return Ok(value=nodes)


# NOTE: Links to a node we do not have are skipped and counted (skipped_link_count in the ingestion
#   span).
# IMPROVE: a skipped link is silent apart from that count. A warning-level check would catch a
#   missing record sooner.
def attach_links(
    nodes: Mapping[str, CustomerScopedDataPoint], links: Iterable[LinkDraft]
) -> tuple[str, ...]:
    """Fill the edge lists in a second pass: the graph has cycles, and the nodes are frozen."""
    skipped: list[str] = []
    unique_links = sorted(
        dict.fromkeys(links),
        key=lambda link: (link.source_id, link.relation.value, link.target_id),
    )
    for link in unique_links:
        source, target = nodes.get(link.source_id), nodes.get(link.target_id)
        if source is None or target is None:
            skipped.append(f"{link.source_id}:{link.relation.value}:{link.target_id}")
            continue
        if (type(source), link.relation, type(target)) not in ALLOWED_LINKS:
            message = (
                f"{link.source_id} {link.relation.value} {link.target_id} is not in the edge table"
            )
            raise AssertionError(message)
        edge_list = cast(
            "list[tuple[Edge, DataPoint]]", getattr(source, link.relation.value.lower())
        )
        # STATE EDGE: Cognee reads an edge from a list field, and a cycle needs a second pass.
        edge_list.append((Edge(relationship_type=link.relation.value), target))
    return tuple(skipped)


# NOTE: One customer per call; mixed customers is a typed error. This is how isolation holds at the
#   mapping level.
def map_records_to_graph(
    ingested: Sequence[IngestedRecord],
    resolutions: Mapping[str, str],
    catalog: Mapping[str, CatalogEntry],
    traits: Sequence[TraitRecord] = (),
) -> Result[GraphBuild, MappingError]:
    customer_ids = {item.record.customer_id for item in ingested}
    customer_ids |= {trait.customer_id for trait in traits}
    if not customer_ids:
        return Err(error=MissingCustomerProfile())
    if len(customer_ids) > 1:
        return Err(error=MixedCustomers())
    (customer_id,) = customer_ids
    order_by_chat_id = find_orders_of_chats(ingested, resolutions)
    contributions = [contribute(item, order_by_chat_id, catalog) for item in ingested]
    contributions.extend(contribute_trait(trait) for trait in traits)
    match merge_node_drafts(node for item in contributions for node in item.nodes):
        case Err(error=error):
            return Err(error=error)
        case Ok(value=drafts):
            pass
    if not any(draft.node_type is Customer for draft in drafts.values()):
        return Err(error=MissingCustomerProfile())
    match instantiate_nodes(drafts, customer_id):
        case Err(error=error):
            return Err(error=error)
        case Ok(value=nodes):
            skipped_links = attach_links(
                nodes, (link for item in contributions for link in item.links)
            )
            ordered_nodes = tuple(nodes[business_id] for business_id in sorted(nodes))
            return Ok(value=GraphBuild(nodes=ordered_nodes, skipped_links=skipped_links))
