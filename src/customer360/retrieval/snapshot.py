# ======================================================================
# STUDY NOTES (local study branch only, not for main)
# ======================================================================
# WHAT: A typed, read-only view of one customer's graph: NodeView, EdgeView and CustomerSnapshot
#   with outgoing / incoming / restrict helpers.
# WHY: CLAUDE.md 'read only our DataPoint types': nodes without a business ID or with an unknown
#   type (e.g. Cognee's improve() output) are dropped here, so they can never drive a claim or a
#   verdict.
# FITS IN: built once per query in query_service.py; used by traversal, claims and guard rules.
# ======================================================================

"""The stored graph of one customer as a typed read model, with our node types only.

Cognee can add its own nodes and edges, for example after improve(). They have no business ID or
no known type or relation, so the snapshot drops them. A claim reads only our types.
"""

from collections.abc import Collection, Mapping, Sequence
from datetime import date, datetime

from customer360.domain.contract.base import ContractModel
from customer360.domain.japan_time import as_japan_time
from customer360.domain.vocabulary import EdgeRelation, NodeType

NODE_TYPE_BY_NAME = {node_type.value: node_type for node_type in NodeType}
RELATION_BY_NAME = {relation.value: relation for relation in EdgeRelation}


class NodeView(ContractModel):
    business_id: str
    node_type: NodeType
    properties: Mapping[str, object]

    def text(self, name: str) -> str | None:
        value = self.properties.get(name)
        return None if value is None else str(value)

    def integer(self, name: str) -> int | None:
        value = self.properties.get(name)
        return value if isinstance(value, int) and not isinstance(value, bool) else None

    def number(self, name: str) -> float | None:
        value = self.properties.get(name)
        if isinstance(value, bool):
            return None
        return float(value) if isinstance(value, int | float) else None

    def flag(self, name: str) -> bool:
        return self.properties.get(name) is True

    def moment(self, name: str) -> datetime | None:
        value = self.properties.get(name)
        if isinstance(value, datetime):
            return as_japan_time(value)
        if isinstance(value, str):
            return as_japan_time(datetime.fromisoformat(value))
        return None

    def day(self, name: str) -> date | None:
        value = self.properties.get(name)
        if isinstance(value, datetime):
            return value.date()
        if isinstance(value, date):
            return value
        if isinstance(value, str):
            return date.fromisoformat(value[:10])
        return None


class EdgeView(ContractModel):
    source_id: str
    relation: EdgeRelation
    target_id: str


class CustomerSnapshot(ContractModel):
    customer_id: str
    nodes: Mapping[str, NodeView]
    edges: tuple[EdgeView, ...]

    def outgoing(self, business_id: str, relation: EdgeRelation) -> tuple[NodeView, ...]:
        return tuple(
            self.nodes[edge.target_id]
            for edge in self.edges
            if edge.source_id == business_id and edge.relation == relation
        )

    def incoming(self, business_id: str, relation: EdgeRelation) -> tuple[NodeView, ...]:
        return tuple(
            self.nodes[edge.source_id]
            for edge in self.edges
            if edge.target_id == business_id and edge.relation == relation
        )

    def nodes_of_type(self, node_type: NodeType) -> tuple[NodeView, ...]:
        return tuple(
            node for _business_id, node in sorted(self.nodes.items()) if node.node_type == node_type
        )

    # NOTE: Claims are built on the restricted (visited) snapshot; guard rules get the full
    #   snapshot.
    def restrict(self, business_ids: Collection[str]) -> CustomerSnapshot:
        """The part of the graph that was visited: those nodes and the edges between them."""
        kept = set(business_ids)
        return CustomerSnapshot(
            customer_id=self.customer_id,
            nodes={
                business_id: node for business_id, node in self.nodes.items() if business_id in kept
            },
            edges=tuple(
                edge for edge in self.edges if edge.source_id in kept and edge.target_id in kept
            ),
        )


# NOTE: The allowlist filter. Anything not in NodeType / EdgeRelation is ignored.
def build_snapshot(
    customer_id: str,
    stored_nodes: Mapping[str, Mapping[str, object]],
    stored_edges: Sequence[tuple[str, str, str]],
) -> CustomerSnapshot:
    nodes = {
        business_id: NodeView(
            business_id=business_id,
            node_type=NODE_TYPE_BY_NAME[str(properties["type"])],
            properties=properties,
        )
        for business_id, properties in stored_nodes.items()
        if str(properties.get("type")) in NODE_TYPE_BY_NAME
    }
    edges = tuple(
        EdgeView(source_id=source, relation=RELATION_BY_NAME[relation], target_id=target)
        for source, relation, target in stored_edges
        if relation in RELATION_BY_NAME and source in nodes and target in nodes
    )
    return CustomerSnapshot(customer_id=customer_id, nodes=nodes, edges=edges)
