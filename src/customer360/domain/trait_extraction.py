# ======================================================================
# STUDY NOTES (local study branch only, not for main)
# ======================================================================
# WHAT: The schema of the distill LLM's output: per trait only the key (enum of 6), the source turn
#   and the value parts.
# WHY: The LLM does not choose category, status, speaker or provenance. Code sets them
#   (sessions/trait_extraction.py), so an agent suggestion can never become a requirement.
# ======================================================================

"""What the LLM proposes from a session: a known trait key, the turn and the value.

The LLM does not choose the category, the status or the provenance. Code sets them.
"""

from customer360.domain.contract.base import ContractModel
from customer360.domain.vocabulary import TraitKey


class ExtractedValueField(ContractModel):
    """One named part of a trait value: a text, or a list of items such as two bridge types."""

    name: str
    text: str | None
    items: tuple[str, ...]


class ExtractedTrait(ContractModel):
    # NOTE: Enum, so the LLM can only return one of the six brief 5.6 keys. A seventh key fails
    #   validation.
    trait_key: TraitKey
    turn_ref: str
    value: tuple[ExtractedValueField, ...]


class ExtractedTraits(ContractModel):
    traits: tuple[ExtractedTrait, ...]
