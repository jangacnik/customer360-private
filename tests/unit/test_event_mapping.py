"""Event mapping: records, read facts and resolutions become DataPoints and edges (DESIGN 2)."""

import json
from datetime import date, datetime

from customer360.datapoints.entities import (
    FamilyMember,
    OpticalProfile,
    Order,
    ProductSku,
    Ticket,
)
from customer360.datapoints.events import RefundEvent, SubscriptionStatusEvent
from customer360.datapoints.trait import CustomerTrait
from customer360.domain.read_facts import ReadFacts
from customer360.domain.result import Err
from customer360.domain.vocabulary import (
    FulfilmentState,
    SourceType,
    Speaker,
    SubscriptionStatus,
)
from customer360.ingestion.event_mapping import (
    ConflictingNodeType,
    MissingCustomerProfile,
    MixedCustomers,
    map_records_to_graph,
)
from support_graph import (
    ALL_RECORDS,
    CATALOG,
    CUSTOMER_ID,
    EVENTS,
    FACTS_BY_RECORD_ID,
    RECORDED_AT,
    RESOLUTIONS,
    SAMPLE_TRAITS,
    STEP_ONE,
    STEP_ONE_EDGES,
    STEP_SEVEN_EDGES,
    build_graph,
    extract_edges,
    ingest,
    node_by_business_id,
    typed_node,
)


def test_the_step_one_records_give_exactly_the_edges_of_the_design() -> None:
    """DESIGN.md section 2 and the Q1-Q4 claims: every link of the data, and no other."""
    assert extract_edges(build_graph()) == STEP_ONE_EDGES


def test_the_step_seven_record_adds_the_visit_the_sku_and_the_new_profile() -> None:
    """Brief 8 step 7: SVC-610 is ingested later and adds only its own links."""
    assert extract_edges(build_graph(ALL_RECORDS)) == STEP_ONE_EDGES | STEP_SEVEN_EDGES


def test_node_properties_come_from_the_records_and_the_read_facts() -> None:
    """Plan D-09: system records set the states; the facts fill the typed fields."""
    graph = build_graph(ALL_RECORDS)
    order = typed_node(graph, "ORD-5001", Order)
    assert order.fulfilment_state == FulfilmentState.DELIVERED
    assert order.amount_jpy == 13000
    assert typed_node(graph, "RFD-882", RefundEvent).amount_jpy == 13000
    status_event = typed_node(graph, "SYS-MSG-01", SubscriptionStatusEvent)
    assert status_event.new_status == SubscriptionStatus.CANCELLED
    assert typed_node(graph, "RX-2024-01", OpticalProfile).pd_mm == 62.0
    assert typed_node(graph, "RX-2024-02", OpticalProfile).pd_mm == 60.0
    cancellation_ticket = typed_node(graph, "TCK-1309", Ticket)
    assert cancellation_ticket.language == "de"
    assert cancellation_ticket.cancellation_requested
    assert cancellation_ticket.lasik_planned_on == date(2026, 1, 22)
    assert typed_node(graph, "RTN-101", Ticket).return_approved
    leo = typed_node(graph, "FAM-LEO-01", FamilyMember)
    assert (leo.name, leo.relation) == ("Leo", "son")
    assert typed_node(graph, "FAM-HANA-02", FamilyMember).name == "Hana"


def test_a_chat_cannot_set_an_order_state() -> None:
    """Brief 6.2 and DESIGN.md section 2: a chat sets only a return approval and a cancellation."""
    facts = {
        **FACTS_BY_RECORD_ID,
        "TCK-1102": ReadFacts(fulfilment_state=FulfilmentState.DISPATCHED, amount_jpy=1),
    }
    graph = build_graph(ingest(EVENTS["step_1"][:21], facts))
    order = typed_node(graph, "ORD-5003", Order)
    assert order.fulfilment_state is None
    assert order.amount_jpy == 16500


def test_an_unresolved_return_ticket_links_the_refund_to_the_original_payment_order() -> None:
    """Brief 7.2: with no resolution, the refund still belongs to the order that was paid."""
    graph = build_graph(resolutions={"TCK-902": "ORD-5003"})
    edges = extract_edges(graph)
    assert ("ORD-5001", "REFUNDED_BY", "RFD-882") in edges
    assert not any(relation == "RETURN_INITIATED" for _, relation, _ in edges)


def test_the_same_records_give_the_same_nodes_and_edges() -> None:
    """INV-1: a re-ingest adds no node and no edge; the node IDs come from the business IDs."""
    first, second = build_graph(ALL_RECORDS), build_graph(ALL_RECORDS)
    assert {str(node.id) for node in first.nodes} == {str(node.id) for node in second.nodes}
    assert extract_edges(first) == extract_edges(second)


def test_a_shorter_history_gives_a_subset_of_the_nodes() -> None:
    """Ingest order: the graph of the first records is part of the graph of all records."""
    prefix = {str(node.id) for node in build_graph(STEP_ONE[:10]).nodes}
    full = {str(node.id) for node in build_graph(STEP_ONE).nodes}
    assert prefix <= full


def test_a_link_to_a_record_that_is_not_there_is_skipped_and_reported() -> None:
    """Records arrive one by one: a foreign key may name a record that comes later."""
    chat = {
        "id": "TCK-X",
        "customer_id": CUSTOMER_ID,
        "date": "2026-02-01",
        "type": "chat_transcript",
        "log": "[User]: hello",
        "order_id": "ORD-9999",
    }
    graph = build_graph([*STEP_ONE, *ingest([chat])])
    assert "ORD-9999:REPORTED_IN:TCK-X" in graph.skipped_links
    assert "TCK-X" in node_by_business_id(graph)


def test_every_node_belongs_to_the_customer_and_keeps_the_time_of_its_record() -> None:
    """DESIGN.md section 2: customer_id, observed_at from the record, recorded_at from the clock."""
    nodes = node_by_business_id(build_graph())
    assert all(node.customer_id == CUSTOMER_ID for node in nodes.values())
    order = nodes["ORD-5001"]
    assert order.observed_at == datetime.fromisoformat("2024-03-10T00:00:00+09:00")
    assert order.recorded_at == RECORDED_AT


def test_a_sku_takes_its_facts_from_the_catalog_and_leaves_the_rest_unverified() -> None:
    """Brief 7: the catalog is the only source of product facts; a missing field is None."""
    sku = typed_node(build_graph(ALL_RECORDS), "AU2090T-1A", ProductSku)
    assert (sku.published_material, sku.nose_pad_spec) == ("Resin", "Asian fit")
    assert sku.weight_g == 8.5


def test_records_of_two_customers_are_an_error() -> None:
    """INV-2: one customer, one graph, one dataset."""
    other = ingest(EVENTS["step_1"][21:23])
    outcome = map_records_to_graph([*STEP_ONE, *other], RESOLUTIONS, CATALOG)
    assert outcome == Err(error=MixedCustomers())


def test_records_without_a_profile_are_an_error() -> None:
    """The customer node needs the profile record."""
    outcome = map_records_to_graph(STEP_ONE[1:], RESOLUTIONS, CATALOG)
    assert outcome == Err(error=MissingCustomerProfile())


def test_one_business_id_used_for_two_node_types_is_an_error() -> None:
    """A business ID names one node: an order that reuses a ticket ID cannot be merged."""
    clash = {**EVENTS["step_1"][1], "id": "TCK-771"}
    outcome = map_records_to_graph([*STEP_ONE, *ingest([clash])], RESOLUTIONS, CATALOG)
    assert outcome == Err(error=ConflictingNodeType(business_id="TCK-771"))


def test_a_refund_links_to_the_order_of_a_return_chat_that_names_its_order() -> None:
    """Brief 7.2: the returned order comes from the return ticket, also with an order ID."""
    raw_records = [
        {**raw, "order_id": "ORD-5002"} if raw["id"] == "RTN-101" else raw
        for raw in EVENTS["step_1"][:21]
    ]
    edges = extract_edges(build_graph(ingest(raw_records), {"TCK-902": "ORD-5003"}))
    assert ("ORD-5002", "RETURN_INITIATED", "RTN-101") in edges
    assert ("ORD-5002", "REFUNDED_BY", "RFD-882") in edges
    assert ("ORD-5001", "REFUNDED_BY", "RFD-882") not in edges


def test_traits_become_nodes_linked_to_the_customer() -> None:
    """Brief 6.3: the distilled traits are CustomerTrait nodes, the source of truth for traits."""
    graph = build_graph(STEP_ONE, None, SAMPLE_TRAITS)
    assert extract_edges(graph) == STEP_ONE_EDGES | {
        (CUSTOMER_ID, "HAS_TRAIT", "TRAIT-A"),
        (CUSTOMER_ID, "HAS_TRAIT", "TRAIT-B"),
    }
    trait = typed_node(graph, "TRAIT-A", CustomerTrait)
    assert (trait.trait_key, trait.source_type, trait.speaker) == (
        "frame_preference",
        SourceType.USER_REPORTED,
        Speaker.CUSTOMER,
    )
    assert trait.source_ref == "SESSION-LINE-88#2"
    assert json.loads(trait.value_json) == {"bridge": ["keyhole", "saddle"]}
    assert trait.observed_at == datetime.fromisoformat("2026-11-18T10:02:00+09:00")


def test_a_trait_of_another_customer_is_an_error() -> None:
    """INV-2: a graph holds the traits of one customer only."""
    foreign_trait = SAMPLE_TRAITS[0].model_copy(update={"customer_id": "CUST-JP-2077"})
    outcome = map_records_to_graph(STEP_ONE, RESOLUTIONS, CATALOG, (foreign_trait,))
    assert outcome == Err(error=MixedCustomers())


def test_an_order_keeps_the_redacted_text_of_its_record_as_its_description() -> None:
    """Retrieval finds the orders that a question names (for example a product) by this text."""
    graph = build_graph(ALL_RECORDS)
    assert "Aviator" in (typed_node(graph, "ORD-5001", Order).description or "")
    assert "Rx RX-2024-01" in (typed_node(graph, "ORD-5003", Order).description or "")
    assert "Replacement order dispatched" in (
        typed_node(graph, "ORD-5002", Order).description or ""
    )
    assert "1234" not in " ".join(
        node.description or "" for node in graph.nodes if isinstance(node, Order)
    )
