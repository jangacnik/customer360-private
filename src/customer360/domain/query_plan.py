"""What the planner LLM returns: the intents of a question and the anchors that it names."""

from customer360.domain.contract.base import ContractModel
from customer360.domain.vocabulary import QueryIntent


class QueryPlan(ContractModel):
    """The planner reads. Code decides which nodes the anchors are and what to visit."""

    intents: tuple[QueryIntent, ...]
    mentioned_ids: tuple[str, ...]
    product_words: tuple[str, ...]
