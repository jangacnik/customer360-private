"""Distilled traits and the distill result (brief 5.2)."""

from collections.abc import Mapping
from datetime import datetime

from pydantic import JsonValue

from customer360.domain.contract.base import ContractModel
from customer360.domain.vocabulary import (
    DiscardReason,
    SourceType,
    Speaker,
    TraitCategory,
    TraitStatus,
)


class TraitRecord(ContractModel):
    trait_id: str
    customer_id: str
    trait_key: str
    category: TraitCategory
    status: TraitStatus
    value: Mapping[str, JsonValue]
    source_type: SourceType
    speaker: Speaker
    source_ref: str
    observed_at: datetime
    recorded_at: datetime


class DiscardedTurn(ContractModel):
    turn_ref: str
    reason: DiscardReason


class DistillResult(ContractModel):
    traits: tuple[TraitRecord, ...]
    discarded_turns: tuple[DiscardedTurn, ...]
