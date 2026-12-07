# ======================================================================
# STUDY NOTES (local study branch only, not for main)
# ======================================================================
# WHAT: The schema of the planner LLM's output: intents (enum), IDs mentioned in the question,
#   product words.
# WHY: 'The LLM reads, code decides': the planner only classifies. Code picks the nodes and the
#   edges to walk.
# FITS IN: retrieval/planner.py produces it; retrieval/traversal.py consumes it.
# ======================================================================

"""What the planner LLM returns: the intents of a question and the anchors that it names."""

from customer360.domain.contract.base import ContractModel
from customer360.domain.vocabulary import QueryIntent


class QueryPlan(ContractModel):
    """The planner reads. Code decides which nodes the anchors are and what to visit."""

    intents: tuple[QueryIntent, ...]
    mentioned_ids: tuple[str, ...]
    product_words: tuple[str, ...]
