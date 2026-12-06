"""Shared graph builders for the mapping and the Cognee tests: the data pack as records."""

import asyncio
import json
from collections.abc import Mapping, Sequence
from datetime import datetime
from pathlib import Path

from cognee.modules.graph.utils.get_graph_from_model import get_graph_from_model

from customer360.adapters.cognee_store import StoredGraph
from customer360.adapters.redaction import Redactor
from customer360.datapoints.base import CustomerScopedDataPoint
from customer360.domain.catalog import CatalogEntry
from customer360.domain.contract.traits import TraitRecord
from customer360.domain.read_facts import ReadFacts
from customer360.domain.records import SourceRecord
from customer360.domain.result import Err, Ok
from customer360.domain.time_reference import RelativeOffset
from customer360.domain.vocabulary import (
    EdgeRelation,
    FulfilmentState,
    SourceType,
    Speaker,
    SubscriptionStatus,
    TimeDirection,
    TimeReferenceKind,
    TimeUnit,
    TraitCategory,
    TraitStatus,
)
from customer360.ingestion.event_mapping import (
    GraphBuild,
    IngestedRecord,
    map_records_to_graph,
)
from customer360.ingestion.record_parsing import parse_record
from customer360.retrieval.snapshot import CustomerSnapshot, build_snapshot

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
    traits: Sequence[TraitRecord] = (),
) -> GraphBuild:
    outcome = map_records_to_graph(
        ingested, RESOLUTIONS if resolutions is None else resolutions, CATALOG, traits
    )
    match outcome:
        case Ok(value=graph):
            return graph
        case Err(error=error):
            raise AssertionError(error)


def node_by_business_id(graph: GraphBuild) -> dict[str, CustomerScopedDataPoint]:
    return {node.business_id: node for node in graph.nodes}


def extract_edges(graph: GraphBuild) -> set[tuple[str, str, str]]:
    added_nodes: dict[str, bool] = {}
    added_edges: dict[str, bool] = {}
    business_id_by_node_id = {str(node.id): node.business_id for node in graph.nodes}
    all_edges: list[tuple[str, str, str, dict[str, object]]] = []
    for root in graph.nodes:
        _nodes, edges = asyncio.run(get_graph_from_model(root, added_nodes, added_edges))
        all_edges.extend(edges)
    return {
        (business_id_by_node_id[str(source)], relation, business_id_by_node_id[str(target)])
        for source, target, relation, _properties in all_edges
    }


def typed_node[NodeType: CustomerScopedDataPoint](
    graph: GraphBuild, business_id: str, node_type: type[NodeType]
) -> NodeType:
    node = node_by_business_id(graph)[business_id]
    assert type(node) is node_type
    return node


def make_sample_trait(trait_id: str, trait_key: str, source_type: SourceType) -> TraitRecord:
    is_agent = source_type == SourceType.AGENT_SUGGESTED
    return TraitRecord(
        trait_id=trait_id,
        customer_id=CUSTOMER_ID,
        trait_key=trait_key,
        category=TraitCategory.RECOMMENDATION if is_agent else TraitCategory.PREFERENCE,
        status=TraitStatus.SUGGESTION if is_agent else TraitStatus.PREFERENCE,
        value={"bridge": ["keyhole", "saddle"]},
        source_type=source_type,
        speaker=Speaker.AGENT if is_agent else Speaker.CUSTOMER,
        source_ref="SESSION-LINE-88#2",
        observed_at=datetime.fromisoformat("2026-11-18T10:02:00+09:00"),
        recorded_at=RECORDED_AT,
    )


SAMPLE_TRAITS = (
    make_sample_trait("TRAIT-A", "frame_preference", SourceType.USER_REPORTED),
    make_sample_trait("TRAIT-B", "plano_blue_light_suggestion", SourceType.AGENT_SUGGESTED),
)


def snapshot_of(graph: GraphBuild, customer_id: str = CUSTOMER_ID) -> CustomerSnapshot:
    """The snapshot of a built graph, as the store would give it back (types and values)."""
    edge_field_names = {relation.value.lower() for relation in EdgeRelation}
    nodes = {
        node.business_id: {**node.model_dump(exclude=edge_field_names), "type": type(node).__name__}
        for node in graph.nodes
    }
    return build_snapshot(customer_id, nodes, sorted(extract_edges(graph)))


def stored_graph_of(graph: GraphBuild) -> StoredGraph:
    """What the Cognee store gives back for a built graph, without Cognee."""
    edge_field_names = {relation.value.lower() for relation in EdgeRelation}
    nodes = {
        node.business_id: {**node.model_dump(exclude=edge_field_names), "type": type(node).__name__}
        for node in graph.nodes
    }
    return StoredGraph(nodes=nodes, edges=tuple(sorted(extract_edges(graph))), other_node_count=0)
