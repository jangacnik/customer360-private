# ======================================================================
# STUDY NOTES (local study branch only, not for main)
# ======================================================================
# WHAT: Raw event dict -> typed SourceRecord, with PII redacted first.
# WHY: Redaction runs before validation, storage, prompts and traces (CLAUDE.md privacy rules).
# FITS IN: first step of ingestion_service.ingest_event.
# ======================================================================

"""Parse a raw record into a typed record. Contact data and free text are redacted first."""

from collections.abc import Mapping

from pydantic import TypeAdapter

from customer360.adapters.redaction import Redactor
from customer360.adapters.validation import validate_data
from customer360.domain.contract.base import ContractModel
from customer360.domain.records import SourceRecord
from customer360.domain.result import Err, Ok, Result
from customer360.domain.vocabulary import RecordType

STRUCTURAL_FIELDS = frozenset({"id", "customer_id", "type", "date"})
RECORD_TYPE_VALUES = frozenset(member.value for member in RecordType)
SOURCE_RECORD_ADAPTER: TypeAdapter[SourceRecord] = TypeAdapter(SourceRecord)


class UnknownRecordType(ContractModel):
    """The raw type value is untrusted text, so the error does not carry it."""


class InvalidRecord(ContractModel):
    problems: str


type RecordParseError = UnknownRecordType | InvalidRecord


# NOTE: phone/email fields become keyed tokens; every other text field gets free-text redaction;
#   IDs, type and date stay as they are.
def redact_field(field_name: str, value: object, customer_id: str, redactor: Redactor) -> object:
    match value:
        case str() if field_name == "phone":
            return redactor.tokenize_phone(value, customer_id)
        case str() if field_name == "email":
            return redactor.tokenize_email(value, customer_id)
        case str() if field_name not in STRUCTURAL_FIELDS:
            return redactor.redact_text(value, customer_id)
        case _:
            return value


def has_known_record_type(raw: Mapping[str, object]) -> bool:
    match raw.get("type"):
        case str() as record_type:
            return record_type in RECORD_TYPE_VALUES
        case _:
            return False


# NOTE: An unknown `type` is a typed error (UnknownRecordType), not an exception.
def parse_record(
    raw: Mapping[str, object], redactor: Redactor
) -> Result[SourceRecord, RecordParseError]:
    if not has_known_record_type(raw):
        return Err(error=UnknownRecordType())
    match raw.get("customer_id"):
        case str() as customer_id:
            return parse_redacted_record(raw, customer_id, redactor)
        case _:
            return Err(error=InvalidRecord(problems="customer_id: string_type"))


def parse_redacted_record(
    raw: Mapping[str, object], customer_id: str, redactor: Redactor
) -> Result[SourceRecord, RecordParseError]:
    redacted_raw = {
        field_name: redact_field(field_name, value, customer_id, redactor)
        for field_name, value in raw.items()
    }
    match validate_data(SOURCE_RECORD_ADAPTER, redacted_raw):
        case Ok(value=record):
            return Ok(value=record)
        case Err(error=problems):
            return Err(error=InvalidRecord(problems=problems.summary))
