# ======================================================================
# STUDY NOTES (local study branch only, not for main)
# ======================================================================
# WHAT: Bounded graph walk: from anchor nodes, breadth-first, both directions, only along the edges
#   allowed for each intent.
# WHY: Brief 6.4: fetch only the relevant k-hop neighbourhood; expected_results caps nodes_visited
#   per query.
# FITS IN: query_service.query360 after the planner.
# ======================================================================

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

# NOTE: Limits per walk: 4 hops, 20 nodes. Several intents can each add up to 20 nodes.
MAX_HOPS = 4
MAX_NODES = 20
# NOTE: The edge allowlist per intent. E.g. order_lifecycle never follows HAS_TRAIT, so traits stay
#   out of order questions.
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


# NOTE: Anchors are IDs named in the question (only if they exist in this customer's snapshot, so a
#   foreign ID is ignored), else orders matched by product words.
def find_named_anchors(
    snapshot: CustomerSnapshot, intent: QueryIntent, plan: QueryPlan
) -> tuple[str, ...]:
    """The nodes that the question names by ID or by product words. A foreign ID is ignored."""
    anchor_type = ANCHOR_TYPES[intent]
    named = [
        business_id
        for business_id in plan.mentioned_ids
        if business_id in snapshot.nodes and snapshot.nodes[business_id].node_type == anchor_type
    ]
    if named:
        return tuple(sorted(set(named)))
    if intent == QueryIntent.ORDER_LIFECYCLE and plan.product_words:
        orders = snapshot.nodes_of_type(NodeType.ORDER)
        scores = {
            order.business_id: count_matching_words(order, plan.product_words) for order in orders
        }
        best_score = max(scores.values(), default=0)
        if best_score > 0:
            return tuple(
                sorted(business_id for business_id, score in scores.items() if score == best_score)
            )
    return ()


# NOTE: Fallback: every node of the intent's anchor type.
# IMPROVE: for a customer with many orders this fallback could hit the node cap. Fine for this data
#   size.
def find_anchors(
    snapshot: CustomerSnapshot, intent: QueryIntent, plan: QueryPlan
) -> tuple[str, ...]:
    """Named anchors, else every node of the anchor type of the intent."""
    named = find_named_anchors(snapshot, intent, plan)
    if named:
        return named
    return tuple(sorted(node.business_id for node in snapshot.nodes_of_type(ANCHOR_TYPES[intent])))


# NOTE: Classic BFS with a seen-set. Direction comes from our own edge list, because Cognee's
#   get_edges ignores direction.
def walk(
    snapshot: CustomerSnapshot, anchors: Sequence[str], allowed: Collection[EdgeRelation]
) -> tuple[str, ...]:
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
    return tuple(visited)


def traverse(
    snapshot: CustomerSnapshot, plan: QueryPlan, session_turns: Sequence[SessionTurn] = ()
) -> Subgraph:
    visited: dict[str, None] = {}
    if snapshot.customer_id in snapshot.nodes:
        visited[snapshot.customer_id] = None
    is_deferred = {
        intent: intent == QueryIntent.ORDER_LIFECYCLE
        and len(plan.intents) > 1
        and not find_named_anchors(snapshot, intent, plan)
        for intent in plan.intents
    }
    # An order intent that names no order waits: it follows the orders that the other intents found.
    for intent in sorted(plan.intents, key=lambda item: is_deferred[item]):
        anchors = find_anchors(snapshot, intent, plan)
        if is_deferred[intent]:
            found_orders = tuple(
                business_id
                for business_id in visited
                if snapshot.nodes[business_id].node_type == NodeType.ORDER
            )
            anchors = found_orders or anchors
        allowed = INTENT_RELATIONS[intent]
        start = [snapshot.customer_id, *anchors] if EdgeRelation.HAS_TRAIT in allowed else anchors
        for business_id in walk(
            snapshot, [node for node in start if node in snapshot.nodes], allowed
        ):
            visited[business_id] = None
    # NOTE: The SKU attached in the live session is added to the visited nodes only when a session
    #   is active (INV-4).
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
