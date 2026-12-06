"""Customer snapshot: the stored graph of one customer, typed, our node types only."""

from datetime import date, datetime

from customer360.datapoints.edges import EDGE_SPECS
from customer360.domain.vocabulary import EdgeRelation, NodeType
from customer360.retrieval.snapshot import CustomerSnapshot, build_snapshot

CUSTOMER_ID = "CUST-A"
NODES = {
    "CUST-A": {"business_id": "CUST-A", "type": "Customer", "customer_id": "CUST-A"},
    "ORD-1": {
        "business_id": "ORD-1",
        "type": "Order",
        "amount_jpy": 13000,
        "observed_at": datetime.fromisoformat("2024-03-10T00:00:00+09:00"),
        "recorded_at": "2026-12-03T14:12:00+09:00",
        "return_approved": True,
        "pd_mm": 62.0,
        "lasik_planned_on": date(2026, 1, 22),
        "language": "de",
    },
    "ORD-2": {"business_id": "ORD-2", "type": "Order"},
    "Store-A": {"business_id": "Store-A", "type": "RetailStore"},
    "GENERIC-1": {"business_id": "GENERIC-1", "type": "EntityType"},
}
EDGES = (
    ("CUST-A", "PLACED", "ORD-1"),
    ("CUST-A", "PLACED", "ORD-2"),
    ("ORD-1", "REPLACED_BY", "ORD-2"),
    ("ORD-1", "PURCHASED_AT", "Store-A"),
    ("ORD-1", "is_a", "GENERIC-1"),
    ("ORD-1", "belongs_to_set", "ORD-2"),
)


def make_snapshot() -> CustomerSnapshot:
    return build_snapshot(CUSTOMER_ID, NODES, EDGES)


def test_only_nodes_of_our_types_and_edges_of_our_relations_are_kept() -> None:
    """Brief option (a): Cognee-generated nodes and edges never drive a claim."""
    snapshot = make_snapshot()
    assert set(snapshot.nodes) == {"CUST-A", "ORD-1", "ORD-2", "Store-A"}
    assert {(edge.source_id, edge.relation, edge.target_id) for edge in snapshot.edges} == {
        ("CUST-A", EdgeRelation.PLACED, "ORD-1"),
        ("CUST-A", EdgeRelation.PLACED, "ORD-2"),
        ("ORD-1", EdgeRelation.REPLACED_BY, "ORD-2"),
        ("ORD-1", EdgeRelation.PURCHASED_AT, "Store-A"),
    }


def test_edges_are_read_in_both_directions_from_the_stored_direction() -> None:
    """The direction of an edge is its stored direction, source to target."""
    snapshot = make_snapshot()
    assert [node.business_id for node in snapshot.outgoing("ORD-1", EdgeRelation.REPLACED_BY)] == [
        "ORD-2"
    ]
    assert [node.business_id for node in snapshot.incoming("ORD-2", EdgeRelation.REPLACED_BY)] == [
        "ORD-1"
    ]
    assert snapshot.outgoing("ORD-2", EdgeRelation.REPLACED_BY) == ()
    assert [node.business_id for node in snapshot.nodes_of_type(NodeType.ORDER)] == [
        "ORD-1",
        "ORD-2",
    ]


def test_typed_accessors_read_values_whatever_the_stored_form() -> None:
    """The store may give a datetime or its text, a date or its text: the accessors accept both."""
    order = make_snapshot().nodes["ORD-1"]
    assert order.integer("amount_jpy") == 13000
    assert order.number("pd_mm") == 62.0
    assert order.flag("return_approved") is True
    assert order.text("language") == "de"
    assert order.moment("observed_at") == datetime.fromisoformat("2024-03-10T00:00:00+09:00")
    assert order.moment("recorded_at") == datetime.fromisoformat("2026-12-03T14:12:00+09:00")
    assert order.day("lasik_planned_on") == date(2026, 1, 22)


def test_a_missing_or_null_value_is_none_and_a_missing_flag_is_false() -> None:
    """Brief 7: a missing fact means unverified, never a guess."""
    order = make_snapshot().nodes["ORD-2"]
    assert order.integer("amount_jpy") is None
    assert order.text("language") is None
    assert order.moment("observed_at") is None
    assert order.day("lasik_planned_on") is None
    assert order.flag("return_approved") is False


def test_the_node_type_enum_names_exactly_the_datapoint_classes() -> None:
    """The stored type is the class name, so the enum and the classes must not drift apart."""
    class_names = {
        spec_type.__name__
        for spec in EDGE_SPECS
        for spec_type in (spec.source_type, spec.target_type)
    }
    assert {node_type.value for node_type in NodeType} == class_names


def test_a_restricted_snapshot_keeps_the_visited_nodes_and_their_edges() -> None:
    """A claim never mentions a node that the query did not visit."""
    restricted = make_snapshot().restrict({"ORD-1", "ORD-2"})
    assert set(restricted.nodes) == {"ORD-1", "ORD-2"}
    assert [(edge.source_id, edge.target_id) for edge in restricted.edges] == [("ORD-1", "ORD-2")]
