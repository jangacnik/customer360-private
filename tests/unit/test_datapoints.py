"""DataPoints and edges: the typed graph schema (brief 6.1, DESIGN.md section 2)."""

from datetime import datetime

import pytest
from cognee.infrastructure.engine import DataPoint, Edge
from cognee.modules.graph.utils.get_graph_from_model import get_graph_from_model
from pydantic import ValidationError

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
from customer360.datapoints.events import LifecycleEvent, RefundEvent, SubscriptionStatusEvent
from customer360.datapoints.trait import CustomerTrait
from customer360.domain.vocabulary import (
    EdgeRelation,
    SourceType,
    Speaker,
    TraitCategory,
    TraitStatus,
)

OBSERVED_AT = datetime.fromisoformat("2025-02-10T00:00:00+09:00")
RECORDED_AT = datetime.fromisoformat("2026-12-03T14:12:00+09:00")

DESIGN_EDGES = {
    ("Customer", "PLACED", "Order"),
    ("Order", "PURCHASED_AT", "RetailStore"),
    ("Order", "REPORTED_IN", "Ticket"),
    ("Subscription", "REPORTED_IN", "Ticket"),
    ("ServiceVisit", "SERVICED_AT", "RetailStore"),
    ("ServiceVisit", "SERVICES", "Order"),
    ("Order", "REPLACED_BY", "Order"),
    ("Order", "RETURN_INITIATED", "Ticket"),
    ("Order", "REFUNDED_BY", "RefundEvent"),
    ("RefundEvent", "REFUND_CHARGED_AGAINST", "Order"),
    ("Ticket", "RESOLVED_BY", "Order"),
    ("Subscription", "STARTED_BY", "Order"),
    ("Membership", "STARTED_BY", "Order"),
    ("Subscription", "CANCELLED_BY", "SubscriptionStatusEvent"),
    ("Subscription", "CANCELLATION_REQUESTED_IN", "Ticket"),
    ("Order", "REDEEMED_UNDER", "Membership"),
    ("Order", "BENEFICIARY", "FamilyMember"),
    ("Order", "USES_PROFILE", "OpticalProfile"),
    ("OpticalProfile", "SUPERSEDED_BY", "OpticalProfile"),
    ("OpticalProfile", "VERIFIED_BY", "ServiceVisit"),
    ("ServiceVisit", "FIT_CHECKED", "ProductSku"),
    ("Customer", "HAS_TRAIT", "CustomerTrait"),
}
CUSTOMER_PERSON_FIELDS: dict[str, object] = {
    "name": "Customer A",
    "city": "Tokyo",
    "occupation": "Designer",
    "phone_token": "[PHONE:abcdefghijkl]",
    "email_token": "[EMAIL:abcdefghijkl]",
}
TRAIT_FIELDS: dict[str, object] = {
    "trait_key": "frame_preference",
    "category": TraitCategory.PREFERENCE,
    "status": TraitStatus.PREFERENCE,
    "value_json": '{"material":"titanium"}',
    "source_type": SourceType.USER_REPORTED,
    "speaker": Speaker.CUSTOMER,
    "source_ref": "SESSION-A#2",
}
EXTRA_REQUIRED_FIELDS: dict[type[CustomerScopedDataPoint], dict[str, object]] = {
    Customer: CUSTOMER_PERSON_FIELDS,
    FamilyMember: {"name": "Leo", "relation": "son"},
    CustomerTrait: TRAIT_FIELDS,
}
ALL_NODE_TYPES: tuple[type[CustomerScopedDataPoint], ...] = (
    Customer,
    FamilyMember,
    RetailStore,
    ProductSku,
    Order,
    Ticket,
    ServiceVisit,
    Subscription,
    Membership,
    OpticalProfile,
    RefundEvent,
    SubscriptionStatusEvent,
    CustomerTrait,
)


def build_edge(relation: EdgeRelation, target: DataPoint) -> tuple[Edge, DataPoint]:
    return (Edge(relationship_type=relation.value), target)


def build_node[NodeType: CustomerScopedDataPoint](
    node_type: type[NodeType], business_id: str, **fields: object
) -> NodeType:
    return node_type.model_validate(
        {
            "business_id": business_id,
            "customer_id": "CUST-A",
            "observed_at": OBSERVED_AT,
            "recorded_at": RECORDED_AT,
            **EXTRA_REQUIRED_FIELDS.get(node_type, {}),
            **fields,
        }
    )


def build_graph_with_every_edge() -> tuple[CustomerScopedDataPoint, ...]:
    """Targets first: the nodes are frozen, so an edge needs its target before its source."""
    store = build_node(RetailStore, "Store-A")
    sku = build_node(ProductSku, "SKU-A")
    member = build_node(FamilyMember, "FAM-A")
    status_event = build_node(SubscriptionStatusEvent, "SYS-A")
    trait = build_node(CustomerTrait, "TRAIT-A")
    order_base = build_node(Order, "ORD-BASE")
    refund = build_node(
        RefundEvent,
        "RFD-A",
        refund_charged_against=[build_edge(EdgeRelation.REFUND_CHARGED_AGAINST, order_base)],
    )
    ticket = build_node(
        Ticket, "TCK-A", resolved_by=[build_edge(EdgeRelation.RESOLVED_BY, order_base)]
    )
    membership = build_node(
        Membership, "MEM-A", started_by=[build_edge(EdgeRelation.STARTED_BY, order_base)]
    )
    subscription = build_node(
        Subscription,
        "SUB-A",
        reported_in=[build_edge(EdgeRelation.REPORTED_IN, ticket)],
        started_by=[build_edge(EdgeRelation.STARTED_BY, order_base)],
        cancelled_by=[build_edge(EdgeRelation.CANCELLED_BY, status_event)],
        cancellation_requested_in=[build_edge(EdgeRelation.CANCELLATION_REQUESTED_IN, ticket)],
    )
    visit = build_node(
        ServiceVisit,
        "SVC-A",
        serviced_at=[build_edge(EdgeRelation.SERVICED_AT, store)],
        services=[build_edge(EdgeRelation.SERVICES, order_base)],
        fit_checked=[build_edge(EdgeRelation.FIT_CHECKED, sku)],
    )
    profile_new = build_node(
        OpticalProfile, "RX-2", verified_by=[build_edge(EdgeRelation.VERIFIED_BY, visit)]
    )
    profile_old = build_node(
        OpticalProfile, "RX-1", superseded_by=[build_edge(EdgeRelation.SUPERSEDED_BY, profile_new)]
    )
    order_main = build_node(
        Order,
        "ORD-MAIN",
        purchased_at=[build_edge(EdgeRelation.PURCHASED_AT, store)],
        reported_in=[build_edge(EdgeRelation.REPORTED_IN, ticket)],
        replaced_by=[build_edge(EdgeRelation.REPLACED_BY, order_base)],
        return_initiated=[build_edge(EdgeRelation.RETURN_INITIATED, ticket)],
        refunded_by=[build_edge(EdgeRelation.REFUNDED_BY, refund)],
        redeemed_under=[build_edge(EdgeRelation.REDEEMED_UNDER, membership)],
        beneficiary=[build_edge(EdgeRelation.BENEFICIARY, member)],
        uses_profile=[build_edge(EdgeRelation.USES_PROFILE, profile_old)],
    )
    customer = build_node(
        Customer,
        "CUST-A",
        placed=[build_edge(EdgeRelation.PLACED, order_main)],
        has_trait=[build_edge(EdgeRelation.HAS_TRAIT, trait)],
    )
    return (customer, subscription, order_main, profile_old)


async def extract_edge_triples(
    roots: tuple[CustomerScopedDataPoint, ...],
) -> set[tuple[str, str, str]]:
    added_nodes: dict[str, bool] = {}
    added_edges: dict[str, bool] = {}
    node_type_by_id: dict[str, str] = {}
    all_edges: list[tuple[str, str, str, dict[str, object]]] = []
    for root in roots:
        nodes, edges = await get_graph_from_model(root, added_nodes, added_edges)
        node_type_by_id.update({str(node.id): type(node).__name__ for node in nodes})
        all_edges.extend(edges)
    return {
        (node_type_by_id[str(source_id)], relation, node_type_by_id[str(target_id)])
        for source_id, target_id, relation, _properties in all_edges
    }


def test_edge_relation_names_match_the_design_table() -> None:
    """DESIGN.md section 2: 20 relation names; the brief 6.1 list is a subset."""
    assert {relation.value for relation in EdgeRelation} == {
        relation_name for _source, relation_name, _target in DESIGN_EDGES
    }
    assert len(EdgeRelation) == 20
    brief_names = {
        "PURCHASED_AT",
        "REPORTED_IN",
        "REPLACED_BY",
        "SERVICED_AT",
        "RETURN_INITIATED",
        "REFUNDED_BY",
        "CANCELLED_BY",
        "REDEEMED_UNDER",
        "SUPERSEDED_BY",
    }
    assert brief_names <= {relation.value for relation in EdgeRelation}


def test_edge_specs_match_the_design_table_and_name_a_field_on_the_source() -> None:
    """DESIGN.md section 2: each edge has a source type, a target type and a direction."""
    spec_triples = {
        (spec.source_type.__name__, spec.relation.value, spec.target_type.__name__)
        for spec in EDGE_SPECS
    }
    assert spec_triples == DESIGN_EDGES
    for spec in EDGE_SPECS:
        assert spec.relation.value.lower() in spec.source_type.model_fields


async def test_the_graph_extractor_finds_exactly_the_design_edges() -> None:
    """INV-1 basis: Cognee turns our edge fields into the table of DESIGN.md section 2."""
    assert await extract_edge_triples(build_graph_with_every_edge()) == DESIGN_EDGES


@pytest.mark.parametrize("node_type", ALL_NODE_TYPES)
def test_identity_is_the_business_id_and_a_rebuild_gives_the_same_node_id(
    node_type: type[CustomerScopedDataPoint],
) -> None:
    """Brief 6.1 and plan D-09: identity_fields make a re-ingest add nothing."""
    assert node_type.model_fields["metadata"].default == {
        "identity_fields": ["business_id"],
        "index_fields": [],
    }
    assert build_node(node_type, "ID-1").id == build_node(node_type, "ID-1").id
    assert build_node(node_type, "ID-1").id != build_node(node_type, "ID-2").id


@pytest.mark.parametrize("node_type", ALL_NODE_TYPES)
def test_every_node_has_customer_and_time_fields_and_is_frozen(
    node_type: type[CustomerScopedDataPoint],
) -> None:
    """DESIGN.md section 2: customer_id, observed_at and recorded_at; CLAUDE.md: frozen."""
    node = build_node(node_type, "ID-1")
    assert node.customer_id == "CUST-A"
    assert node.observed_at == OBSERVED_AT
    assert node.recorded_at == RECORDED_AT
    with pytest.raises(ValidationError):
        node.customer_id = "CUST-B"  # type: ignore[misc]  # the test proves that assignment fails


def test_lifecycle_events_are_subtypes_of_lifecycle_event() -> None:
    """Brief 6.1: LifecycleEvent with subtypes RefundEvent and SubscriptionStatusEvent."""
    assert issubclass(RefundEvent, LifecycleEvent)
    assert issubclass(SubscriptionStatusEvent, LifecycleEvent)


def test_a_sku_without_catalog_facts_is_valid_and_keeps_them_unverified() -> None:
    """Brief 7 and CLAUDE.md section 5: a missing catalog field means unverified (None)."""
    sku = build_node(ProductSku, "SKU-A")
    assert sku.nose_pad_spec is None
    assert sku.published_material is None
    assert sku.supported_lenses is None


def test_a_trait_node_carries_full_provenance() -> None:
    """Brief 5.2: source_type, speaker and a turn-level source_ref on every trait."""
    trait = build_node(CustomerTrait, "TRAIT-A")
    assert (trait.source_type, trait.speaker, trait.source_ref) == (
        SourceType.USER_REPORTED,
        Speaker.CUSTOMER,
        "SESSION-A#2",
    )
