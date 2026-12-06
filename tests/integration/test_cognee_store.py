"""Cognee store: INV-1 re-ingest, INV-2 isolation and stored properties (needs the key)."""

from datetime import date, datetime

import pytest
import pytest_asyncio

from customer360.adapters.cognee_store import CogneeStore
from customer360.retrieval.snapshot import build_snapshot
from support_graph import (
    ALL_RECORDS,
    EVENTS,
    STEP_ONE,
    STEP_ONE_EDGES,
    STEP_SEVEN_EDGES,
    build_graph,
    ingest,
)

pytestmark = [
    pytest.mark.cognee,
    pytest.mark.asyncio(loop_scope="module"),
]
OTHER_CUSTOMER_ID = "CUST-JP-2077"
FIRST_CUSTOMER_ID = "CUST-JP-1042"


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def store() -> CogneeStore:
    cognee_store = CogneeStore()
    await cognee_store.reset()
    return cognee_store


async def test_reingest_adds_no_node_and_no_edge(store: CogneeStore) -> None:
    """INV-1: the same graph twice gives the same counts, and exactly the DESIGN edges."""
    graph = build_graph(STEP_ONE)
    await store.add_graph(FIRST_CUSTOMER_ID, graph.nodes)
    first = await store.read_graph(FIRST_CUSTOMER_ID)
    await store.add_graph(FIRST_CUSTOMER_ID, build_graph(STEP_ONE).nodes)
    second = await store.read_graph(FIRST_CUSTOMER_ID)
    assert (len(first.nodes), len(first.edges)) == (len(second.nodes), len(second.edges))
    assert set(first.edges) == STEP_ONE_EDGES
    assert len(first.edges) == len(STEP_ONE_EDGES)
    assert first.other_node_count == 0


async def test_a_later_record_adds_only_its_own_nodes_and_edges(store: CogneeStore) -> None:
    """Brief 8 step 7: SVC-610 arrives later; the graph keeps what it had."""
    before = await store.read_graph(FIRST_CUSTOMER_ID)
    await store.add_graph(FIRST_CUSTOMER_ID, build_graph(ALL_RECORDS).nodes)
    after = await store.read_graph(FIRST_CUSTOMER_ID)
    assert set(after.edges) == STEP_ONE_EDGES | STEP_SEVEN_EDGES
    assert set(before.nodes) < set(after.nodes)


async def test_another_customer_has_its_own_dataset(store: CogneeStore) -> None:
    """INV-2: a node of one customer is never visible in the dataset of another."""
    other_records = ingest(EVENTS["step_1"][21:24])
    await store.add_graph(OTHER_CUSTOMER_ID, build_graph(other_records, {}).nodes)
    first_customer = await store.read_graph(FIRST_CUSTOMER_ID)
    other_customer = await store.read_graph(OTHER_CUSTOMER_ID)
    assert "ORD-7001" in other_customer.nodes
    assert "ORD-7001" not in first_customer.nodes
    assert "ORD-5001" not in other_customer.nodes
    assert {node["customer_id"] for node in first_customer.nodes.values()} == {FIRST_CUSTOMER_ID}
    assert {node["customer_id"] for node in other_customer.nodes.values()} == {OTHER_CUSTOMER_ID}


async def test_typed_properties_are_stored(store: CogneeStore) -> None:
    """The fields that the guards and claims read are in the graph, with their values."""
    graph = await store.read_graph(FIRST_CUSTOMER_ID)
    order = graph.nodes["ORD-5001"]
    assert order["amount_jpy"] == 13000
    assert order["fulfilment_state"] == "DELIVERED"
    assert str(order["observed_at"]).startswith("2024-03-10")
    assert graph.nodes["RX-2024-01"]["pd_mm"] == 62.0
    assert graph.nodes["TCK-1309"]["language"] == "de"


async def test_a_sku_stores_its_catalog_facts(store: CogneeStore) -> None:
    """Brief 7: the SKU node keeps the catalog facts and leaves the unknown ones empty."""
    graph = await store.read_graph(FIRST_CUSTOMER_ID)
    sku = graph.nodes["AU2090T-1A"]
    assert sku["nose_pad_spec"] == "Asian fit"
    assert sku["type"] == "ProductSku"


async def test_the_snapshot_reads_stored_values_as_stored(store: CogneeStore) -> None:
    """Real Cognee gives text for dates and times: the typed accessors must read them."""
    graph = await store.read_graph(FIRST_CUSTOMER_ID)
    snapshot = build_snapshot(FIRST_CUSTOMER_ID, graph.nodes, graph.edges)
    order = snapshot.nodes["ORD-5001"]
    assert order.integer("amount_jpy") == 13000
    assert order.moment("observed_at") == datetime.fromisoformat("2024-03-10T00:00:00+09:00")
    assert "Aviator" in (order.text("description") or "")
    cancellation_ticket = snapshot.nodes["TCK-1309"]
    assert cancellation_ticket.flag("cancellation_requested") is True
    assert cancellation_ticket.day("lasik_planned_on") == date(2026, 1, 22)
    assert snapshot.nodes["RX-2024-01"].number("pd_mm") == 62.0
    assert set(snapshot.nodes) == set(graph.nodes)
