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
    trait_key: TraitKey
    turn_ref: str
    value: tuple[ExtractedValueField, ...]


class ExtractedTraits(ContractModel):
    traits: tuple[ExtractedTrait, ...]
