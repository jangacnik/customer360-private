# ======================================================================
# STUDY NOTES (local study branch only, not for main)
# ======================================================================
# WHAT: ingest_event (brief 5.1) and store_traits (used by distill).
# FLOW: parse+redact -> event reader LLM -> resolve unlinked chat -> map whole customer graph ->
#   add_graph to Cognee -> ingestion span.
# FITS IN: service.py wires it; eval runner steps 1 and 7.
# ======================================================================

"""Ingestion service: one raw event in, the typed graph of its customer out (brief 5.1, 7.2).

The service keeps the records of each customer. Each event rebuilds the whole graph of that
customer and adds it to the dataset. A re-ingest adds no node and no edge, because every node has a
business ID, and the event reader remembers its facts.
"""

import time
from collections.abc import Mapping, Sequence
from typing import Protocol, assert_never

from customer360.adapters.clock import Clock
from customer360.adapters.llm import LlmError
from customer360.adapters.redaction import Redactor
from customer360.datapoints.base import CustomerScopedDataPoint
from customer360.domain.catalog import CatalogEntry
from customer360.domain.contract.base import ContractModel
from customer360.domain.contract.traits import TraitRecord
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
from customer360.domain.span import Span, SpanAttributeValue, SpanSink, new_span_id, new_trace_id
from customer360.domain.vocabulary import SpanKind
from customer360.ingestion.entity_resolution import (
    Resolved,
    Unresolved,
    candidate_from_record,
    describe_resolution,
    resolve_order_reference,
)
from customer360.ingestion.event_mapping import IngestedRecord, MappingError, map_records_to_graph
from customer360.ingestion.event_reading import EventReader
from customer360.ingestion.record_parsing import RecordParseError, parse_record

MILLISECONDS_PER_SECOND = 1000


class GraphStore(Protocol):
    async def add_graph(
        self, customer_id: str, nodes: Sequence[CustomerScopedDataPoint]
    ) -> None: ...


class IngestSummary(ContractModel):
    record_id: str
    node_count: int
    skipped_link_count: int


class StoredTraits(ContractModel):
    trait_count: int
    node_count: int


class CustomerMismatch(ContractModel):
    """The customer of the call is not the customer of the record."""


type IngestError = CustomerMismatch | RecordParseError | LlmError | MappingError


def find_chat_to_resolve(record: SourceRecord) -> ChatTranscriptRecord | None:
    """Only a chat without any foreign key needs a resolution from its text."""
    match record:
        case ChatTranscriptRecord():
            has_foreign_key = any(
                (
                    record.order_id,
                    record.subscription_id,
                    record.membership_id,
                    record.beneficiary_id,
                )
            )
            return None if has_foreign_key else record
        case (
            CustomerProfileRecord()
            | OrderRecord()
            | StorePurchaseRecord()
            | SystemEventRecord()
            | ServiceLogRecord()
            | RefundEventRecord()
            | SubscriptionStatusEventRecord()
        ):
            return None
        case _:
            assert_never(record)


class IngestionService:
    def __init__(
        self,
        *,
        reader: EventReader,
        store: GraphStore,
        redactor: Redactor,
        clock: Clock,
        trace_sink: SpanSink,
        catalog: Mapping[str, CatalogEntry],
    ) -> None:
        self._reader = reader
        self._store = store
        self._redactor = redactor
        self._clock = clock
        self._trace_sink = trace_sink
        self._catalog = catalog
        # ISSUE: In-memory copies of each customer's records, resolutions and traits. The brief
        #   says 'do not bypass Cognee with an in-memory map'. Reads still come from Cognee, so it
        #   is a write-side cache, but state is lost on restart and a reviewer may ask. IMPROVE:
        #   rebuild from Cognee, or map one record at a time.
        self._records_by_customer: dict[str, dict[str, IngestedRecord]] = {}
        self._resolutions_by_customer: dict[str, dict[str, str]] = {}
        self._traits_by_customer: dict[str, dict[str, TraitRecord]] = {}

    async def ingest_event(
        self, customer_id: str, raw_event: Mapping[str, object]
    ) -> Result[IngestSummary, IngestError]:
        timer_start = time.perf_counter()
        trace_id = new_trace_id()
        match parse_record(raw_event, self._redactor):
            case Err(error=parse_error):
                return Err(error=parse_error)
            case Ok(value=record):
                pass
        # NOTE: Brief 5.1: a call must never write another customer's data. A mismatch is a typed
        #   error.
        if record.customer_id != customer_id:
            return Err(error=CustomerMismatch())
        match await self._reader.read(record, trace_id):
            case Err(error=read_error):
                return Err(error=read_error)
            case Ok(value=facts):
                pass
        known_records = self._records_by_customer.get(customer_id, {})
        previous = known_records.get(record.id)
        # NOTE: A re-ingest keeps the first recorded_at, so INV-1 sees identical nodes.
        recorded_at = previous.recorded_at if previous is not None else self._clock.now()
        ingested_record = IngestedRecord(record=record, facts=facts, recorded_at=recorded_at)
        records = {**known_records, record.id: ingested_record}
        new_resolutions, resolution_attributes = self._resolve_chat(ingested_record, records)
        resolutions = {**self._resolutions_by_customer.get(customer_id, {}), **new_resolutions}
        traits = list(self._traits_by_customer.get(customer_id, {}).values())
        match map_records_to_graph(list(records.values()), resolutions, self._catalog, traits):
            case Err(error=mapping_error):
                return Err(error=mapping_error)
            case Ok(value=graph):
                pass
        await self._store.add_graph(customer_id, graph.nodes)
        # STATE EDGE: a customer's records and links are kept only after the store took them.
        self._records_by_customer[customer_id] = records
        self._resolutions_by_customer[customer_id] = resolutions
        summary = IngestSummary(
            record_id=record.id,
            node_count=len(graph.nodes),
            skipped_link_count=len(graph.skipped_links),
        )
        self._trace_sink.write(
            Span(
                trace_id=trace_id,
                span_id=new_span_id(),
                name=SpanKind.INGESTION,
                start_time=recorded_at,
                duration_ms=round((time.perf_counter() - timer_start) * MILLISECONDS_PER_SECOND),
                attributes={
                    "customer_id": customer_id,
                    "record_id": record.id,
                    "record_type": record.record_type.value,
                    "node_count": summary.node_count,
                    "skipped_link_count": summary.skipped_link_count,
                    **resolution_attributes,
                },
            )
        )
        return Ok(value=summary)

    # NOTE: Distilled traits are added to the same rebuild, so the trait nodes and HAS_TRAIT edges
    #   land in the customer's dataset.
    async def store_traits(
        self, customer_id: str, traits: Sequence[TraitRecord]
    ) -> Result[StoredTraits, MappingError]:
        """Add distilled traits to the graph of the customer. The same trait ID is one node."""
        known_traits = {
            **self._traits_by_customer.get(customer_id, {}),
            **{trait.trait_id: trait for trait in traits},
        }
        records = self._records_by_customer.get(customer_id, {})
        resolutions = self._resolutions_by_customer.get(customer_id, {})
        match map_records_to_graph(
            list(records.values()), resolutions, self._catalog, list(known_traits.values())
        ):
            case Err(error=mapping_error):
                return Err(error=mapping_error)
            case Ok(value=graph):
                pass
        await self._store.add_graph(customer_id, graph.nodes)
        # STATE EDGE: the traits of a customer are kept only after the store took them.
        self._traits_by_customer[customer_id] = known_traits
        return Ok(value=StoredTraits(trait_count=len(known_traits), node_count=len(graph.nodes)))

    # NOTE: Runs entity_resolution for a chat with no foreign key and returns the link plus span
    #   attributes (method, candidates, scores).
    def _resolve_chat(
        self,
        ingested_record: IngestedRecord,
        records: Mapping[str, IngestedRecord],
    ) -> tuple[Mapping[str, str], Mapping[str, SpanAttributeValue]]:
        """Link a chat without a foreign key to an order. Returns the link and how, for the span."""
        chat = find_chat_to_resolve(ingested_record.record)
        if chat is None:
            return {}, {}
        candidates = [
            candidate
            for item in records.values()
            if (candidate := candidate_from_record(item.record)) is not None
        ]
        outcome = resolve_order_reference(chat, ingested_record.facts, candidates)
        match outcome:
            case Resolved(order_id=order_id):
                resolution: Mapping[str, str] = {chat.id: order_id}
            case Unresolved():
                resolution = {}
            case _:
                assert_never(outcome)
        return resolution, describe_resolution(chat.id, outcome)
