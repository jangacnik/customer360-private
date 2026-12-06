"""Ingestion service: one raw event in, one customer graph out (brief 5.1, 7.2, INV-1)."""

from collections.abc import Sequence
from datetime import datetime
from typing import cast

from pydantic import BaseModel

from customer360.adapters.llm import (
    LlmMessage,
    ParsedReply,
    TransportExhausted,
    TransportFailure,
    TransportOutcome,
)
from customer360.adapters.redaction import Redactor
from customer360.datapoints.base import CustomerScopedDataPoint
from customer360.datapoints.entities import Order
from customer360.domain.read_facts import ReadFacts
from customer360.domain.result import Err, Ok
from customer360.domain.span import Span
from customer360.domain.time_reference import NamedPastMonth, RelativeOffset
from customer360.domain.vocabulary import (
    SpanKind,
    TimeDirection,
    TimeReferenceKind,
    TimeUnit,
)
from customer360.ingestion.event_mapping import MissingCustomerProfile
from customer360.ingestion.event_reading import EventReader
from customer360.ingestion.ingestion_service import (
    CustomerMismatch,
    IngestionService,
    IngestSummary,
)
from customer360.ingestion.record_parsing import UnknownRecordType
from support_graph import CATALOG, CUSTOMER_ID, EVENTS, RECORDED_AT, SAMPLE_TRAITS
from support_llm import make_client_with_transport

FIRST_CUSTOMER_RECORDS: list[dict[str, object]] = EVENTS["step_1"][:21]
RAW_BY_ID = {str(raw["id"]): raw for raw in FIRST_CUSTOMER_RECORDS}
LATER_TIME = datetime.fromisoformat("2026-12-04T09:00:00+09:00")
WEEKS_AGO = RelativeOffset(
    kind=TimeReferenceKind.RELATIVE_OFFSET,
    quantity=2,
    unit=TimeUnit.WEEK,
    direction=TimeDirection.AGO,
)
LAST_MARCH = NamedPastMonth(kind=TimeReferenceKind.NAMED_PAST_MONTH, month=3)


def facts_for_text(text: str) -> ReadFacts:
    """What a good reader answers for the two chats that carry no order ID."""
    if "two weeks ago" in text:
        return ReadFacts(
            referenced_time=WEEKS_AGO,
            referenced_store="the Shibuya store",
            product_words=("prescription", "sunglasses"),
        )
    if "from last March" in text:
        return ReadFacts(
            referenced_time=LAST_MARCH,
            refers_to_replacement=True,
            return_approved=True,
            product_words=("John", "Dillinger", "Aviators"),
        )
    return ReadFacts()


class KeywordTransport:
    def __init__(self, failures_first: int = 0) -> None:
        self.call_count = 0
        self._failures_left = failures_first

    async def call[ValueType: BaseModel](
        self, *, model: str, messages: tuple[LlmMessage, ...], output_type: type[ValueType]
    ) -> TransportOutcome[ValueType]:
        self.call_count += 1
        if self._failures_left > 0:
            self._failures_left -= 1
            return TransportFailure(reason="timeout")
        reply = ParsedReply(
            value=facts_for_text(messages[1].content), input_tokens=1, output_tokens=1
        )
        return cast("TransportOutcome[ValueType]", reply)


class RecordingStore:
    def __init__(self) -> None:
        self.calls: list[tuple[str, Sequence[CustomerScopedDataPoint]]] = []

    async def add_graph(self, customer_id: str, nodes: Sequence[CustomerScopedDataPoint]) -> None:
        self.calls.append((customer_id, tuple(nodes)))


class SequenceClock:
    def __init__(self, times: Sequence[datetime]) -> None:
        self._times = list(times)

    def now(self) -> datetime:
        return self._times.pop(0) if len(self._times) > 1 else self._times[0]


def make_service(
    transport: KeywordTransport | None = None, times: Sequence[datetime] = (RECORDED_AT,)
) -> tuple[IngestionService, RecordingStore, KeywordTransport, list[Span]]:
    transport = transport or KeywordTransport()
    client, sink, _ = make_client_with_transport(transport)
    store = RecordingStore()
    service = IngestionService(
        reader=EventReader(client),
        store=store,
        redactor=Redactor(hash_key="test-hash-key", secret_values=()),
        clock=SequenceClock(times),
        trace_sink=sink,
        catalog=CATALOG,
    )
    return service, store, transport, sink.spans


def ingestion_spans(spans: list[Span]) -> list[Span]:
    return [span for span in spans if span.name == SpanKind.INGESTION]


def business_ids(nodes: Sequence[CustomerScopedDataPoint]) -> set[str]:
    return {node.business_id for node in nodes}


async def ingest_all(service: IngestionService) -> None:
    for raw in FIRST_CUSTOMER_RECORDS:
        outcome = await service.ingest_event(CUSTOMER_ID, raw)
        assert isinstance(outcome, Ok), outcome


async def test_a_profile_goes_into_the_dataset_of_its_customer() -> None:
    """Brief 5.1: ingest_event stores the typed graph of the customer."""
    service, store, transport, _ = make_service()
    outcome = await service.ingest_event(CUSTOMER_ID, RAW_BY_ID[CUSTOMER_ID])
    assert outcome == Ok(
        value=IngestSummary(record_id=CUSTOMER_ID, node_count=1, skipped_link_count=0)
    )
    [(customer_id, nodes)] = store.calls
    assert customer_id == CUSTOMER_ID
    assert business_ids(nodes) == {CUSTOMER_ID}
    assert transport.call_count == 0


async def test_every_record_of_the_first_customer_is_ingested_and_two_links_are_resolved() -> None:
    """Brief 7.2: TCK-902 and RTN-101 are linked from their text, and the trace says how."""
    service, store, _, spans = make_service()
    await ingest_all(service)
    _, last_nodes = store.calls[-1]
    assert {"ORD-5003", "TCK-902", "RTN-101", "RFD-882", "FAM-HANA-02"} <= business_ids(last_nodes)
    by_record = {str(span.attributes["record_id"]): span for span in ingestion_spans(spans)}
    assert by_record["TCK-902"].attributes["resolved_order_id"] == "ORD-5003"
    assert by_record["RTN-101"].attributes["resolved_order_id"] == "ORD-5002"
    assert by_record["TCK-902"].attributes["method"] == "scored_candidates"
    candidates = by_record["RTN-101"].attributes["candidates"]
    assert isinstance(candidates, tuple)
    assert candidates[0].startswith("ORD-5002:")


async def test_the_refund_links_to_the_returned_order_through_the_resolved_ticket() -> None:
    """Brief 7.2: RFD-882 does not name the returned order; the resolved RTN-101 does."""
    service, store, _, _ = make_service()
    await ingest_all(service)
    _, last_nodes = store.calls[-1]
    order = next(node for node in last_nodes if node.business_id == "ORD-5002")
    assert isinstance(order, Order)
    assert [target.business_id for _, target in order.refunded_by] == ["RFD-882"]


async def test_a_re_ingest_asks_the_llm_nothing_and_gives_the_same_nodes() -> None:
    """INV-1: a second ingest of a record reads the same facts and adds no node."""
    service, store, transport, _ = make_service()
    await service.ingest_event(CUSTOMER_ID, RAW_BY_ID[CUSTOMER_ID])
    await service.ingest_event(CUSTOMER_ID, RAW_BY_ID["ORD-5001"])
    calls_after_first = transport.call_count
    await service.ingest_event(CUSTOMER_ID, RAW_BY_ID["ORD-5001"])
    assert transport.call_count == calls_after_first
    first_ids = {str(node.id) for node in store.calls[1][1]}
    second_ids = {str(node.id) for node in store.calls[2][1]}
    assert first_ids == second_ids


async def test_recorded_at_is_the_first_ingest_time_and_does_not_move_on_a_re_ingest() -> None:
    """Brief 5.2: recorded_at is when our system recorded it, from the injected clock."""
    service, store, _, _ = make_service(times=[RECORDED_AT, RECORDED_AT, LATER_TIME])
    await service.ingest_event(CUSTOMER_ID, RAW_BY_ID[CUSTOMER_ID])
    await service.ingest_event(CUSTOMER_ID, RAW_BY_ID["ORD-5001"])
    await service.ingest_event(CUSTOMER_ID, RAW_BY_ID["ORD-5001"])
    order = next(node for node in store.calls[2][1] if node.business_id == "ORD-5001")
    assert order.recorded_at == RECORDED_AT


async def test_a_record_of_another_customer_is_an_error() -> None:
    """INV-2: the customer of the call and the customer of the record must be the same."""
    service, store, _, _ = make_service()
    outcome = await service.ingest_event("CUST-JP-2077", RAW_BY_ID["ORD-5001"])
    assert outcome == Err(error=CustomerMismatch())
    assert store.calls == []


async def test_an_unknown_record_type_is_an_error_and_nothing_is_stored() -> None:
    """CLAUDE.md section 3: a business failure is an Err."""
    service, store, _, _ = make_service()
    raw: dict[str, object] = {
        "id": "X-1",
        "customer_id": CUSTOMER_ID,
        "date": "2024-01-01",
        "type": "new",
    }
    outcome = await service.ingest_event(CUSTOMER_ID, raw)
    assert outcome == Err(error=UnknownRecordType())
    assert store.calls == []


async def test_a_failed_llm_read_is_an_error_and_the_record_can_be_ingested_again() -> None:
    """Plan D-12: fail closed. The failed record leaves no trace in the state."""
    service, store, _, _ = make_service(KeywordTransport(failures_first=4))
    await service.ingest_event(CUSTOMER_ID, RAW_BY_ID[CUSTOMER_ID])
    failed = await service.ingest_event(CUSTOMER_ID, RAW_BY_ID["ORD-5001"])
    assert failed == Err(error=TransportExhausted(attempts=4))
    assert len(store.calls) == 1
    retried = await service.ingest_event(CUSTOMER_ID, RAW_BY_ID["ORD-5001"])
    assert isinstance(retried, Ok)
    assert "ORD-5001" in business_ids(store.calls[-1][1])


async def test_a_chat_with_a_foreign_key_is_not_resolved() -> None:
    """Brief 7.2: only a chat without any foreign key needs the resolution."""
    service, _, _, spans = make_service()
    await ingest_all(service)
    by_record = {str(span.attributes["record_id"]): span for span in ingestion_spans(spans)}
    assert "method" not in by_record["TCK-1309"].attributes
    assert "method" not in by_record["TCK-1500"].attributes


async def test_the_ingestion_span_holds_ids_and_counts_and_no_text() -> None:
    """CLAUDE.md section 6: a span holds IDs, enums and counts."""
    service, _, _, spans = make_service()
    await ingest_all(service)
    allowed = {
        "customer_id",
        "record_id",
        "record_type",
        "node_count",
        "skipped_link_count",
        "method",
        "resolved_order_id",
        "candidates",
    }
    assert len(ingestion_spans(spans)) == len(FIRST_CUSTOMER_RECORDS)
    for span in ingestion_spans(spans):
        assert set(span.attributes) <= allowed
        assert span.attributes["customer_id"] == CUSTOMER_ID


async def test_stored_traits_become_nodes_of_the_customer_graph() -> None:
    """Brief 6.3: the distilled traits are the only source of truth for traits."""
    service, store, _, _ = make_service()
    await service.ingest_event(CUSTOMER_ID, RAW_BY_ID[CUSTOMER_ID])
    outcome = await service.store_traits(CUSTOMER_ID, SAMPLE_TRAITS)
    assert isinstance(outcome, Ok)
    assert outcome.value.trait_count == 2
    _, last_nodes = store.calls[-1]
    assert {"TRAIT-A", "TRAIT-B"} <= business_ids(last_nodes)


async def test_storing_the_same_traits_again_adds_no_node() -> None:
    """INV-1: a second distill of the same session gives the same trait IDs and the same nodes."""
    service, store, _, _ = make_service()
    await service.ingest_event(CUSTOMER_ID, RAW_BY_ID[CUSTOMER_ID])
    await service.store_traits(CUSTOMER_ID, SAMPLE_TRAITS)
    await service.store_traits(CUSTOMER_ID, SAMPLE_TRAITS)
    assert business_ids(store.calls[-1][1]) == business_ids(store.calls[-2][1])


async def test_a_later_event_keeps_the_stored_traits_in_the_graph() -> None:
    """Each event rebuilds the graph, so the traits must stay in it."""
    service, store, _, _ = make_service()
    await service.ingest_event(CUSTOMER_ID, RAW_BY_ID[CUSTOMER_ID])
    await service.store_traits(CUSTOMER_ID, SAMPLE_TRAITS)
    await service.ingest_event(CUSTOMER_ID, RAW_BY_ID["ORD-5001"])
    assert {"TRAIT-A", "TRAIT-B", "ORD-5001"} <= business_ids(store.calls[-1][1])


async def test_traits_of_a_customer_without_a_profile_are_an_error() -> None:
    """The traits hang on the customer node, so the customer must be ingested first."""
    service, store, _, _ = make_service()
    outcome = await service.store_traits(CUSTOMER_ID, SAMPLE_TRAITS)
    assert outcome == Err(error=MissingCustomerProfile())
    assert store.calls == []
