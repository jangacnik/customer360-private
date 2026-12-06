"""What the parser LLM returns for a request: slots. Code resolves the IDs from the slots."""

from customer360.domain.contract.base import ContractModel
from customer360.domain.vocabulary import ActionType, LensType


class ActionSlots(ContractModel):
    """One action of a request. The parser reads. Code decides which profile or order it is."""

    action_type: ActionType
    sku: str | None
    lens_type: LensType | None
    profile_id: str | None
    refers_to_original_profile: bool
    target_order_id: str | None
    product_words: tuple[str, ...]


class ParsedActions(ContractModel):
    actions: tuple[ActionSlots, ...]
