# ======================================================================
# STUDY NOTES (local study branch only, not for main)
# ======================================================================
# WHAT: The schema of the action parser LLM's output: one slot set per action.
# WHY: The LLM never picks final IDs. It says what the request mentions;
#   guards/action_resolution.py resolves real IDs from the customer's own graph.
# FITS IN: guards/action_parser.py -> guards/action_resolution.py.
# ======================================================================

"""What the parser LLM returns for a request: slots. Code resolves the IDs from the slots."""

from customer360.domain.contract.base import ContractModel
from customer360.domain.vocabulary import ActionType, LensType


class ActionSlots(ContractModel):
    """One action of a request. The parser reads. Code decides which profile or order it is."""

    action_type: ActionType
    sku: str | None
    lens_type: LensType | None
    profile_id: str | None
    # NOTE: 'copy my original June 2024 prescription' sets this. Code then picks the oldest profile
    #   (Q7 -> RX-2024-01 -> BLOCK).
    refers_to_original_profile: bool
    target_order_id: str | None
    product_words: tuple[str, ...]


class ParsedActions(ContractModel):
    actions: tuple[ActionSlots, ...]
