"""Session turns: the raw turn of the caller, and the redacted turn that we store."""

from collections.abc import Mapping
from datetime import datetime
from typing import Literal

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, field_validator

from customer360.domain.catalog import CatalogEntry
from customer360.domain.contract.base import ContractModel
from customer360.domain.japan_time import as_japan_time
from customer360.domain.vocabulary import Speaker, TraitKey


class CatalogAttachmentReference(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore")

    type: Literal["catalog_record"]
    sku: str


class RawSessionTurn(BaseModel):
    """A turn as the caller sends it. Unknown keys are ignored, so no stray text is stored."""

    model_config = ConfigDict(frozen=True, extra="ignore")

    turn_ref: str
    observed_at: datetime = Field(validation_alias="ts")
    speaker: Speaker
    text: str
    attachments: tuple[CatalogAttachmentReference, ...] = ()

    @field_validator("observed_at", mode="after")
    @classmethod
    def read_naive_datetime_as_jst(cls, value: datetime) -> datetime:
        return as_japan_time(value)


class SessionTurn(ContractModel):
    """A stored turn: redacted text, and the catalog record of each attachment."""

    turn_ref: str
    observed_at: datetime = Field(validation_alias=AliasChoices("observed_at", "ts"))
    speaker: Speaker
    text: str
    catalog_records: tuple[CatalogEntry, ...] = ()


class DerivedTurn(ContractModel):
    """A kept turn of the cleaned session that improve() reads, tagged with its trait keys."""

    turn_ref: str
    observed_at: datetime
    speaker: Speaker
    text: str
    trait_keys: tuple[TraitKey, ...]


class ImproveSummary(ContractModel):
    """The status of each improve() stage, by name. Only persist_session_qa is meant to run."""

    stage_statuses: Mapping[str, str]
