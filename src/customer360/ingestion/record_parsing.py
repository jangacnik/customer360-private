"""Parse a raw record into a typed record. Contact data and free text are redacted first."""

from collections.abc import Mapping

from pydantic import TypeAdapter

from customer360.adapters.redaction import Redactor
from customer360.adapters.validation import validate_data
from customer360.domain.contract.base import ContractModel
from customer360.domain.records import SourceRecord
from customer360.domain.result import Err, Ok, Result
from customer360.domain.vocabulary import RecordType

REDACTED_TEXT_FIELDS = frozenset({"phone", "email", "details", "log"})
SOURCE_RECORD_ADAPTER: TypeAdapter[SourceRecord] = TypeAdapter(SourceRecord)


class UnknownRecordType(ContractModel):
    record_type: str


class InvalidRecord(ContractModel):
    problems: str


type RecordParseError = UnknownRecordType | InvalidRecord


def redact_field(field_name: str, value: object, customer_id: str, redactor: Redactor) -> object:
    match value:
        case str() if field_name in REDACTED_TEXT_FIELDS:
            return redactor.redact_text(value, customer_id)
        case _:
            return value


def parse_record(
    raw: Mapping[str, object], redactor: Redactor
) -> Result[SourceRecord, RecordParseError]:
    record_type = raw.get("type")
    if record_type not in {member.value for member in RecordType}:
        return Err(error=UnknownRecordType(record_type=str(record_type)))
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
