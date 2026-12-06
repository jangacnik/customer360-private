"""Traversal: anchors from the plan, an edge allowlist per intent, a node budget (brief 6.4)."""

import pytest
from test_advisory_claims import LIVE_TURNS

from customer360.domain.query_plan import QueryPlan
from customer360.domain.vocabulary import QueryIntent
from customer360.retrieval.snapshot import CustomerSnapshot
from customer360.retrieval.traversal import MAX_NODES, traverse
from support_expectations import node_failures, node_patterns
from support_graph import ALL_RECORDS, CUSTOMER_ID, STEP_ONE, build_graph, snapshot_of
from support_traits import good_traits

TRAITS = good_traits()
SNAPSHOT = snapshot_of(build_graph(STEP_ONE, None, TRAITS))
PLANS = {
    "Q1": QueryPlan(
        intents=(QueryIntent.ORDER_LIFECYCLE,),
        mentioned_ids=(),
        product_words=("John", "Dillinger", "Aviator", "sunglasses"),
    ),
    "Q2": QueryPlan(intents=(QueryIntent.SERVICE_HISTORY,), mentioned_ids=(), product_words=()),
    "Q3": QueryPlan(
        intents=(QueryIntent.SUBSCRIPTION,), mentioned_ids=("SUB-CONTACT-01",), product_words=()
    ),
    "Q4": QueryPlan(intents=(QueryIntent.MEMBERSHIP_BENEFITS,), mentioned_ids=(), product_words=()),
    "Q5": QueryPlan(intents=(QueryIntent.TRAITS,), mentioned_ids=(), product_words=()),
    "Q6": QueryPlan(intents=(QueryIntent.TRY_ON_ADVISORY,), mentioned_ids=(), product_words=()),
}


@pytest.mark.parametrize("query_id", list(PLANS))
def test_the_visited_nodes_meet_the_expected_results(query_id: str) -> None:
    """Q1 to Q6: the nodes that must be visited, the nodes that must not, and the node cap."""
    turns = LIVE_TURNS if query_id == "Q6" else ()
    subgraph = traverse(SNAPSHOT, PLANS[query_id], turns)
    assert node_failures(subgraph.node_ids, node_patterns(query_id)) == []


def test_the_customer_node_is_always_visited_first() -> None:
    """The example of brief 5.4 starts at the customer."""
    assert traverse(SNAPSHOT, PLANS["Q1"]).node_ids[0] == CUSTOMER_ID


def test_the_product_words_pick_the_orders_that_match_best() -> None:
    """Q1: the Aviator order is the anchor. The other orders are not visited."""
    visited = set(traverse(SNAPSHOT, PLANS["Q1"]).node_ids)
    assert {"ORD-5001", "ORD-5002", "TCK-771", "RTN-101", "RFD-882"} <= visited
    assert not {"ORD-5003", "ORD-5004", "ORD-5007"} & visited


def test_an_id_that_is_not_in_the_graph_of_the_customer_is_ignored() -> None:
    """INV-2: an ID of another customer finds nothing and leaks nothing."""
    plan = QueryPlan(
        intents=(QueryIntent.SUBSCRIPTION,),
        mentioned_ids=("ORD-7001", "SUB-OTHER-9"),
        product_words=(),
    )
    visited = set(traverse(SNAPSHOT, plan).node_ids)
    assert "ORD-7001" not in visited
    assert "SUB-CONTACT-01" in visited  # no valid anchor: all subscriptions of this customer


def test_an_intent_follows_only_its_own_edges() -> None:
    """The subscription walk never reaches an order of the family membership."""
    visited = set(traverse(SNAPSHOT, PLANS["Q3"]).node_ids)
    assert not {"ORD-5007", "CARE-PLUS-01", "FAM-LEO-01"} & visited


def test_the_edges_of_the_result_connect_visited_nodes_only() -> None:
    """edges_traversed names business IDs of visited nodes."""
    subgraph = traverse(SNAPSHOT, PLANS["Q1"])
    assert subgraph.edges
    assert all(
        edge.source_id in subgraph.node_ids and edge.target_id in subgraph.node_ids
        for edge in subgraph.edges
    )


def test_several_intents_give_the_union_and_the_budget_holds() -> None:
    """The INV-2 question asks for orders and prescriptions together."""
    plan = QueryPlan(
        intents=(QueryIntent.ORDER_LIFECYCLE, QueryIntent.PRESCRIPTIONS),
        mentioned_ids=(),
        product_words=(),
    )
    visited = traverse(snapshot_of(build_graph(ALL_RECORDS, None, TRAITS)), plan).node_ids
    assert len(visited) <= 2 * MAX_NODES
    assert "RX-2024-01" in visited


def test_the_result_does_not_depend_on_the_order_of_the_nodes() -> None:
    """INV-1 style stability: the same snapshot and plan give the same subgraph."""
    reversed_snapshot = CustomerSnapshot(
        customer_id=SNAPSHOT.customer_id,
        nodes=dict(reversed(list(SNAPSHOT.nodes.items()))),
        edges=tuple(reversed(SNAPSHOT.edges)),
    )
    first = traverse(SNAPSHOT, PLANS["Q4"])
    second = traverse(reversed_snapshot, PLANS["Q4"])
    assert set(first.node_ids) == set(second.node_ids)


def test_an_unanchored_order_intent_follows_the_orders_of_the_other_intents() -> None:
    """Q2 asks for service and for the purchase: it is not a question about every order."""
    plan = QueryPlan(
        intents=(QueryIntent.SERVICE_HISTORY, QueryIntent.ORDER_LIFECYCLE),
        mentioned_ids=(),
        product_words=(),
    )
    visited = traverse(SNAPSHOT, plan).node_ids
    assert node_failures(visited, node_patterns("Q2")) == []
    assert not {"ORD-5001", "ORD-5004", "ORD-5007"} & set(visited)


def test_an_order_intent_alone_without_an_anchor_covers_all_orders() -> None:
    """With no other intent and no anchor, a lifecycle question is about every order."""
    plan = QueryPlan(intents=(QueryIntent.ORDER_LIFECYCLE,), mentioned_ids=(), product_words=())
    assert {"ORD-5001", "ORD-5004", "ORD-5007"} <= set(traverse(SNAPSHOT, plan).node_ids)
