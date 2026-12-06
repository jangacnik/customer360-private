"""Deterministic per-intent traversal from the anchors with an edge allowlist and a node budget.

The LLM names an intent. Code decides the anchors and walks the graph. It follows only the edges
that the intent allows, in both directions, so a question never reaches the whole graph.
"""

from collections import deque
from collections.abc import Collection, Mapping, Sequence

from customer360.domain.contract.base import ContractModel
from customer360.domain.query_plan import QueryPlan
from customer360.domain.session import SessionTurn
from customer360.domain.vocabulary import EdgeRelation, NodeType, QueryIntent
from customer360.ingestion.entity_resolution import split_words, words_match
from customer360.retrieval.snapshot import CustomerSnapshot, EdgeView, NodeView

MAX_HOPS = 4
MAX_NODES = 20
INTENT_RELATIONS: Mapping[QueryIntent, frozenset[EdgeRelation]] = {
    QueryIntent.ORDER_LIFECYCLE: frozenset(
        {
            EdgeRelation.REPLACED_BY,
            EdgeRelation.REPORTED_IN,
            EdgeRelation.RETURN_INITIATED,
            EdgeRelation.REFUNDED_BY,
            EdgeRelation.RESOLVED_BY,
            EdgeRelation.REFUND_CHARGED_AGAINST,
            EdgeRelation.PURCHASED_AT,
        }
    ),
    QueryIntent.SERVICE_HISTORY: frozenset(
        {
            EdgeRelation.SERVICES,
            EdgeRelation.SERVICED_AT,
            EdgeRelation.PURCHASED_AT,
            EdgeRelation.REPORTED_IN,
        }
    ),
    QueryIntent.SUBSCRIPTION: frozenset(
        {
            EdgeRelation.STARTED_BY,
            EdgeRelation.REPORTED_IN,
            EdgeRelation.RESOLVED_BY,
            EdgeRelation.CANCELLED_BY,
            EdgeRelation.CANCELLATION_REQUESTED_IN,
        }
    ),
    QueryIntent.MEMBERSHIP_BENEFITS: frozenset(
        {
            EdgeRelation.STARTED_BY,
            EdgeRelation.REDEEMED_UNDER,
            EdgeRelation.BENEFICIARY,
            EdgeRelation.REPORTED_IN,
            EdgeRelation.RESOLVED_BY,
            EdgeRelation.REPLACED_BY,
        }
    ),
    QueryIntent.TRAITS: frozenset({EdgeRelation.HAS_TRAIT}),
    QueryIntent.PRESCRIPTIONS: frozenset(
        {EdgeRelation.SUPERSEDED_BY, EdgeRelation.VERIFIED_BY, EdgeRelation.HAS_TRAIT}
    ),
    QueryIntent.TRY_ON_ADVISORY: frozenset(
        {EdgeRelation.SUPERSEDED_BY, EdgeRelation.VERIFIED_BY, EdgeRelation.HAS_TRAIT}
    ),
}
ANCHOR_TYPES: Mapping[QueryIntent, NodeType] = {
    QueryIntent.ORDER_LIFECYCLE: NodeType.ORDER,
    QueryIntent.SERVICE_HISTORY: NodeType.SERVICE_VISIT,
    QueryIntent.SUBSCRIPTION: NodeType.SUBSCRIPTION,
    QueryIntent.MEMBERSHIP_BENEFITS: NodeType.MEMBERSHIP,
    QueryIntent.TRAITS: NodeType.CUSTOMER,
    QueryIntent.PRESCRIPTIONS: NodeType.OPTICAL_PROFILE,
    QueryIntent.TRY_ON_ADVISORY: NodeType.OPTICAL_PROFILE,
}


class Subgraph(ContractModel):
    node_ids: tuple[str, ...]
    edges: tuple[EdgeView, ...]


def count_matching_words(order: NodeView, product_words: Sequence[str]) -> int:
    order_words = split_words(order.text("description") or "")
    return sum(
        any(words_match(product_word.lower(), order_word) for order_word in order_words)
        for product_word in {word.lower() for word in product_words}
    )


def find_anchors(snapshot: CustomerSnapshot, intent: QueryIntent, plan: QueryPlan) -> list[str]:
    """The nodes that the question is about. An ID that is not in this graph is ignored."""
    named = [
        business_id
        for business_id in plan.mentioned_ids
        if business_id in snapshot.nodes
        and snapshot.nodes[business_id].node_type == ANCHOR_TYPES[intent]
    ]
    if named:
        return sorted(set(named))
    candidates = snapshot.nodes_of_type(ANCHOR_TYPES[intent])
    if intent == QueryIntent.ORDER_LIFECYCLE and plan.product_words:
        scores = {
            order.business_id: count_matching_words(order, plan.product_words)
            for order in candidates
        }
        best_score = max(scores.values(), default=0)
        if best_score > 0:
            return sorted(
                business_id for business_id, score in scores.items() if score == best_score
            )
    return sorted(node.business_id for node in candidates)


def walk(
    snapshot: CustomerSnapshot, anchors: Sequence[str], allowed: Collection[EdgeRelation]
) -> list[str]:
    """Breadth first from the anchors, along the allowed edges in both directions."""
    visited: list[str] = []
    seen: set[str] = set()
    queue: deque[tuple[str, int]] = deque((anchor, 0) for anchor in anchors)
    while queue and len(visited) < MAX_NODES:
        business_id, hops = queue.popleft()
        if business_id in seen:
            continue
        seen.add(business_id)
        visited.append(business_id)
        if hops == MAX_HOPS:
            continue
        neighbours = sorted(
            {
                edge.target_id if edge.source_id == business_id else edge.source_id
                for edge in snapshot.edges
                if edge.relation in allowed and business_id in (edge.source_id, edge.target_id)
            }
        )
        queue.extend((neighbour, hops + 1) for neighbour in neighbours)
    return visited


def traverse(
    snapshot: CustomerSnapshot, plan: QueryPlan, session_turns: Sequence[SessionTurn] = ()
) -> Subgraph:
    visited: dict[str, None] = {}
    if snapshot.customer_id in snapshot.nodes:
        visited[snapshot.customer_id] = None
    for intent in plan.intents:
        anchors = find_anchors(snapshot, intent, plan)
        allowed = INTENT_RELATIONS[intent]
        start = [snapshot.customer_id, *anchors] if EdgeRelation.HAS_TRAIT in allowed else anchors
        for business_id in walk(
            snapshot, [node for node in start if node in snapshot.nodes], allowed
        ):
            visited[business_id] = None
    for turn in session_turns:
        for entry in turn.catalog_records:
            visited[entry.sku] = None
    edges = tuple(
        edge
        for edge in snapshot.edges
        if edge.source_id in visited
        and edge.target_id in visited
        and any(edge.relation in INTENT_RELATIONS[intent] for intent in plan.intents)
    )
    return Subgraph(node_ids=tuple(visited), edges=edges)
