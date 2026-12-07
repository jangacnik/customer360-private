# ======================================================================
# STUDY NOTES (local study branch only, not for main)
# ======================================================================
# WHAT: Typed versions of each events.json record type, as a discriminated union on `type`.
# WHY: Parse, do not trust: the raw JSON is validated once at the edge. Date-only values become JST
#   midnight.
# FITS IN: ingestion/record_parsing.py validates into these; event_mapping.py maps them to
#   DataPoints.
# ======================================================================

"""Typed records of events.json (brief 7). Contact data arrives here already tokenized."""

import re
from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

from customer360.domain.japan_time import as_japan_time
from customer360.domain.vocabulary import RecordType

DATE_ONLY_PATTERN = re.compile(r"\d{4}-\d{2}-\d{2}")
JST_MIDNIGHT_SUFFIX = "T00:00:00+09:00"

# NOTE: The profile record must hold a token, never a raw phone. Redaction runs before validation,
#   so a raw phone fails here.
type PhoneToken = Annotated[str, StringConstraints(pattern=r"^\[PHONE:[a-p]{12}\]$")]
type EmailToken = Annotated[str, StringConstraints(pattern=r"^\[EMAIL:[a-p]{12}\]$")]


class SourceRecordBase(BaseModel):
    """Unknown keys are ignored, so a stray key can never carry text into storage."""

    model_config = ConfigDict(frozen=True, extra="ignore")

    id: str
    customer_id: str
    observed_at: datetime = Field(validation_alias="date")

    @field_validator("observed_at", mode="before")
    @classmethod
    def read_date_only_value_as_jst_midnight(cls, value: object) -> object:
        """Brief 7: a date-only value is a JST calendar date."""
        match value:
            case str() if DATE_ONLY_PATTERN.fullmatch(value):
                return f"{value}{JST_MIDNIGHT_SUFFIX}"
            case _:
                return value

    @field_validator("observed_at", mode="after")
    @classmethod
    def read_naive_datetime_as_jst(cls, value: datetime) -> datetime:
        """Brief 7: all times are JST, so a time without an offset is a JST time."""
        return as_japan_time(value)


class CustomerProfileRecord(SourceRecordBase):
    record_type: Literal[RecordType.CUSTOMER_PROFILE] = Field(validation_alias="type")
    name: str
    city: str
    occupation: str
    phone_token: PhoneToken = Field(validation_alias="phone")
    email_token: EmailToken = Field(validation_alias="email")


class OrderRecord(SourceRecordBase):
    record_type: Literal[RecordType.ORDER] = Field(validation_alias="type")
    details: str
    channel: str | None = None
    subscription_id: str | None = None
    membership_id: str | None = None
    beneficiary_id: str | None = None
    beneficiary_name: str | None = None
    beneficiary_relation: str | None = None
    benefit_type: str | None = None


class StorePurchaseRecord(SourceRecordBase):
    record_type: Literal[RecordType.STORE_PURCHASE] = Field(validation_alias="type")
    details: str
    location: str | None = None
    optical_profile_id: str | None = None


class SystemEventRecord(SourceRecordBase):
    record_type: Literal[RecordType.SYSTEM_EVENT] = Field(validation_alias="type")
    details: str
    replaces_order_id: str | None = None
    ticket_id: str | None = None
    subscription_id: str | None = None
    membership_id: str | None = None
    beneficiary_id: str | None = None
    benefit_type: str | None = None


class ChatTranscriptRecord(SourceRecordBase):
    record_type: Literal[RecordType.CHAT_TRANSCRIPT] = Field(validation_alias="type")
    log: str
    order_id: str | None = None
    subscription_id: str | None = None
    membership_id: str | None = None
    beneficiary_id: str | None = None
    beneficiary_name: str | None = None
    beneficiary_relation: str | None = None


class ServiceLogRecord(SourceRecordBase):
    record_type: Literal[RecordType.SERVICE_LOG] = Field(validation_alias="type")
    details: str
    location: str | None = None
    order_id: str | None = None
    ticket_id: str | None = None
    supersedes_optical_profile_id: str | None = None
    new_optical_profile_id: str | None = None
    session_id: str | None = None
    sku: str | None = None


class RefundEventRecord(SourceRecordBase):
    record_type: Literal[RecordType.REFUND_EVENT] = Field(validation_alias="type")
    details: str
    return_ticket_id: str
    original_payment_order_id: str


class SubscriptionStatusEventRecord(SourceRecordBase):
    record_type: Literal[RecordType.SUBSCRIPTION_STATUS_EVENT] = Field(validation_alias="type")
    details: str
    subscription_id: str
    ticket_id: str


# NOTE: Pydantic picks the class by the `type` field (discriminated union).
type SourceRecord = Annotated[
    CustomerProfileRecord
    | OrderRecord
    | StorePurchaseRecord
    | SystemEventRecord
    | ChatTranscriptRecord
    | ServiceLogRecord
    | RefundEventRecord
    | SubscriptionStatusEventRecord,
    Field(discriminator="record_type"),
]
