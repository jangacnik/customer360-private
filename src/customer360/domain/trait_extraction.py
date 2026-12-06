"""What the LLM proposes from a session. Code sets the provenance and the final status."""

from typing import Annotated

from pydantic import StringConstraints

from customer360.domain.contract.base import ContractModel
from customer360.domain.vocabulary import TraitCategory, TraitStatus

type TraitKeyText = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]*$")]


class ExtractedValueField(ContractModel):
    """One named part of a trait value: a text, or a list of items such as two bridge types."""

    name: str
    text: str | None
    items: tuple[str, ...]


class ExtractedTrait(ContractModel):
    trait_key: TraitKeyText
    turn_ref: str
    category: TraitCategory
    status: TraitStatus
    value: tuple[ExtractedValueField, ...]


class ExtractedTraits(ContractModel):
    traits: tuple[ExtractedTrait, ...]
