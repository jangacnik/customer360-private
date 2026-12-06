"""Event mapping: records, read facts and resolutions become DataPoints and edges (DESIGN 2)."""

import asyncio
import json
from collections.abc import Mapping, Sequence
from datetime import date, datetime
from pathlib import Path

from cognee.infrastructure.engine import DataPoint
from cognee.modules.graph.utils.get_graph_from_model import get_graph_from_model

from customer360.adapters.redaction import Redactor
from customer360.datapoints.entities import (
    FamilyMember,
    OpticalProfile,
    Order,
    ProductSku,
    Ticket,
)
from customer360.datapoints.events import RefundEvent, SubscriptionStatusEvent
from customer360.domain.catalog import CatalogEntry
from customer360.domain.read_facts import ReadFacts
from customer360.domain.records import SourceRecord
from customer360.domain.result import Err, Ok
from customer360.domain.time_reference import RelativeOffset
from customer360.domain.vocabulary import (
    FulfilmentState,
    SubscriptionStatus,
    TimeDirection,
    TimeReferenceKind,
    TimeUnit,
)
from customer360.ingestion.event_mapping import (
    ConflictingNodeType,
    GraphBuild,
    IngestedRecord,
    MissingCustomerProfile,
    MixedCustomers,
    map_records_to_graph,
)
from customer360.ingestion.record_parsing import parse_record

EVENTS = json.loads(Path("data/events.json").read_text(encoding="utf-8"))
CATALOG_RAW = json.loads(Path("data/catalog.json").read_text(encoding="utf-8"))
REDACTOR = Redactor(hash_key="test-hash-key", secret_values=())
RECORDED_AT = datetime.fromisoformat("2026-12-03T14:12:00+09:00")
CUSTOMER_ID = "CUST-JP-1042"
CATALOG = {
    sku: CatalogEntry.model_validate(entry)
    for sku, entry in CATALOG_RAW.items()
    if not sku.startswith("_")
}
NEXT_WEEK = RelativeOffset(
    kind=TimeReferenceKind.RELATIVE_OFFSET,
    quantity=1,
    unit=TimeUnit.WEEK,
    direction=TimeDirection.FROM_NOW,
)
FACTS_BY_RECORD_ID = {
    "ORD-5001": ReadFacts(fulfilment_state=FulfilmentState.DELIVERED, amount_jpy=13000),
    "ORD-5002": ReadFacts(fulfilment_state=FulfilmentState.DELIVERED, amount_jpy=0),
    "ORD-5003": ReadFacts(amount_jpy=16500, pd_mm=62.0),
    "SVC-120": ReadFacts(pd_mm=60.0),
    "SVC-610": ReadFacts(pd_mm=60.0),
    "ORD-5004": ReadFacts(amount_jpy=3800),
    "RTN-101": ReadFacts(return_approved=True),
    "RFD-882": ReadFacts(amount_jpy=13000),
    "ORD-5005": ReadFacts(amount_jpy=0),
    "TCK-1309": ReadFacts(cancellation_requested=True, language="de", lasik_reference=NEXT_WEEK),
    "SYS-MSG-01": ReadFacts(subscription_status=SubscriptionStatus.CANCELLED),
}
RESOLUTIONS = {"TCK-902": "ORD-5003", "RTN-101": "ORD-5002"}
STEP_ONE_EDGES = {
    *(("CUST-JP-1042", "PLACED", f"ORD-500{number}") for number in range(1, 9)),
    ("ORD-5003", "PURCHASED_AT", "Store-Shibuya"),
    ("ORD-5001", "REPLACED_BY", "ORD-5002"),
    ("ORD-5007", "REPLACED_BY", "ORD-5008"),
    ("ORD-5001", "REPORTED_IN", "TCK-771"),
    ("SUB-CONTACT-01", "REPORTED_IN", "TCK-1055"),
    ("ORD-5003", "REPORTED_IN", "TCK-902"),
    ("ORD-5003", "REPORTED_IN", "TCK-1102"),
    ("SUB-CONTACT-01", "REPORTED_IN", "TCK-1309"),
    ("ORD-5007", "REPORTED_IN", "TCK-1422"),
    ("TCK-771", "RESOLVED_BY", "ORD-5002"),
    ("TCK-1055", "RESOLVED_BY", "ORD-5005"),
    ("TCK-1422", "RESOLVED_BY", "ORD-5008"),
    ("ORD-5002", "RETURN_INITIATED", "RTN-101"),
    ("ORD-5002", "REFUNDED_BY", "RFD-882"),
    ("RFD-882", "REFUND_CHARGED_AGAINST", "ORD-5001"),
    ("SUB-CONTACT-01", "STARTED_BY", "ORD-5004"),
    ("CARE-PLUS-01", "STARTED_BY", "ORD-5006"),
    ("SUB-CONTACT-01", "CANCELLED_BY", "SYS-MSG-01"),
    ("SUB-CONTACT-01", "CANCELLATION_REQUESTED_IN", "TCK-1309"),
    ("ORD-5007", "REDEEMED_UNDER", "CARE-PLUS-01"),
    ("ORD-5008", "REDEEMED_UNDER", "CARE-PLUS-01"),
    ("ORD-5007", "BENEFICIARY", "FAM-LEO-01"),
    ("ORD-5008", "BENEFICIARY", "FAM-LEO-01"),
    ("ORD-5003", "USES_PROFILE", "RX-2024-01"),
    ("RX-2024-01", "SUPERSEDED_BY", "RX-2024-02"),
    ("RX-2024-02", "VERIFIED_BY", "SVC-120"),
    ("SVC-120", "SERVICED_AT", "Store-Shibuya"),
    ("SVC-440", "SERVICED_AT", "Store-Ikebukuro"),
    ("SVC-120", "SERVICES", "ORD-5003"),
    ("SVC-440", "SERVICES", "ORD-5003"),
}
STEP_SEVEN_EDGES = {
    ("SVC-610", "SERVICED_AT", "Store-Ginza"),
    ("SVC-610", "FIT_CHECKED", "AU2090T-1A"),
    ("RX-2024-02", "SUPERSEDED_BY", "RX-2026-01"),
    ("RX-2026-01", "VERIFIED_BY", "SVC-610"),
}


def parse_raw(raw: Mapping[str, object]) -> SourceRecord:
    match parse_record(raw, REDACTOR):
        case Ok(value=record):
            return record
        case Err(error=error):
            raise AssertionError(error)


def ingest(
    raw_records: Sequence[Mapping[str, object]], facts: dict[str, ReadFacts] | None = None
) -> list[IngestedRecord]:
    facts_by_id = FACTS_BY_RECORD_ID if facts is None else facts
    return [
        IngestedRecord(
            record=parse_raw(raw),
            facts=facts_by_id.get(str(raw["id"]), ReadFacts()),
            recorded_at=RECORDED_AT,
        )
        for raw in raw_records
    ]


STEP_ONE = ingest(EVENTS["step_1"][:21])
ALL_RECORDS = ingest([*EVENTS["step_1"][:21], *EVENTS["step_7"]])


def build_graph(
    ingested: list[IngestedRecord] = STEP_ONE,
    resolutions: dict[str, str] | None = None,
) -> GraphBuild:
    outcome = map_records_to_graph(
        ingested, RESOLUTIONS if resolutions is None else resolutions, CATALOG
    )
    match outcome:
        case Ok(value=graph):
            return graph
        case Err(error=error):
            raise AssertionError(error)


def node_by_business_id(graph: GraphBuild) -> dict[str, DataPoint]:
    return {str(node.business_id): node for node in graph.nodes}  # type: ignore[attr-defined]


def extract_edges(graph: GraphBuild) -> set[tuple[str, str, str]]:
    added_nodes: dict[str, bool] = {}
    added_edges: dict[str, bool] = {}
    business_id_by_node_id: dict[str, str] = {}
    all_edges: list[tuple[str, str, str, dict[str, object]]] = []
    for root in graph.nodes:
        nodes, edges = asyncio.run(get_graph_from_model(root, added_nodes, added_edges))
        business_id_by_node_id.update({str(node.id): str(node.business_id) for node in nodes})  # type: ignore[attr-defined]
        all_edges.extend(edges)
    return {
        (business_id_by_node_id[str(source)], relation, business_id_by_node_id[str(target)])
        for source, target, relation, _properties in all_edges
    }


def test_the_step_one_records_give_exactly_the_edges_of_the_design() -> None:
    """DESIGN.md section 2 and the Q1-Q4 claims: every link of the data, and no other."""
    assert extract_edges(build_graph()) == STEP_ONE_EDGES


def test_the_step_seven_record_adds_the_visit_the_sku_and_the_new_profile() -> None:
    """Brief 8 step 7: SVC-610 is ingested later and adds only its own links."""
    assert extract_edges(build_graph(ALL_RECORDS)) == STEP_ONE_EDGES | STEP_SEVEN_EDGES


def typed_node[NodeType: DataPoint](
    graph: GraphBuild, business_id: str, node_type: type[NodeType]
) -> NodeType:
    node = node_by_business_id(graph)[business_id]
    assert type(node) is node_type
    return node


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
    assert all(node.customer_id == CUSTOMER_ID for node in nodes.values())  # type: ignore[attr-defined]
    order = nodes["ORD-5001"]
    assert order.observed_at == datetime.fromisoformat("2024-03-10T00:00:00+09:00")  # type: ignore[attr-defined]
    assert order.recorded_at == RECORDED_AT  # type: ignore[attr-defined]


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
