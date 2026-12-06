"""Record parsing: raw events.json record to a typed, redacted record (brief 7, plan D-09, D-10)."""

import json
import re
from datetime import datetime
from pathlib import Path

import pytest
import yaml

from customer360.adapters.redaction import Redactor
from customer360.domain.records import (
    ChatTranscriptRecord,
    CustomerProfileRecord,
    OrderRecord,
    RefundEventRecord,
    ServiceLogRecord,
    SourceRecord,
    StorePurchaseRecord,
    SubscriptionStatusEventRecord,
    SystemEventRecord,
)
from customer360.domain.result import Err, Ok
from customer360.domain.vocabulary import RecordType
from customer360.ingestion.record_parsing import InvalidRecord, UnknownRecordType, parse_record

EVENTS = json.loads(Path("data/events.json").read_text(encoding="utf-8"))
RAW_RECORDS: list[dict[str, object]] = [*EVENTS["step_1"], *EVENTS["step_7"]]
RAW_BY_ID = {str(raw["id"]): raw for raw in RAW_RECORDS}
EXPECTED = yaml.safe_load(Path("data/expected_results.yaml").read_text(encoding="utf-8"))
INV7 = next(check for check in EXPECTED["invariants"] if check["id"] == "INV-7")["expect"]
REDACTOR = Redactor(hash_key="test-hash-key", secret_values=())
CLASS_BY_RECORD_TYPE = {
    RecordType.CUSTOMER_PROFILE: CustomerProfileRecord,
    RecordType.ORDER: OrderRecord,
    RecordType.STORE_PURCHASE: StorePurchaseRecord,
    RecordType.SYSTEM_EVENT: SystemEventRecord,
    RecordType.CHAT_TRANSCRIPT: ChatTranscriptRecord,
    RecordType.SERVICE_LOG: ServiceLogRecord,
    RecordType.REFUND_EVENT: RefundEventRecord,
    RecordType.SUBSCRIPTION_STATUS_EVENT: SubscriptionStatusEventRecord,
}


def parse_ok(raw: dict[str, object]) -> SourceRecord:
    match parse_record(raw, REDACTOR):
        case Ok(value=record):
            return record
        case Err(error=error):
            raise AssertionError(error)


def parse_as[RecordClass](record_id: str, record_class: type[RecordClass]) -> RecordClass:
    record = parse_ok(RAW_BY_ID[record_id])
    assert type(record) is record_class
    return record


def test_every_record_of_the_data_pack_parses() -> None:
    """Brief 7: step 1 records in file order, and the step 7 record."""
    assert len(RAW_RECORDS) == len(EVENTS["step_1"]) + len(EVENTS["step_7"])
    assert all(isinstance(parse_record(raw, REDACTOR), Ok) for raw in RAW_RECORDS)


def test_each_record_type_gives_its_own_record_class() -> None:
    """Plan D-05: a discriminated union on the type field."""
    assert {raw["type"] for raw in RAW_RECORDS} == set(CLASS_BY_RECORD_TYPE)
    for record_type, record_class in CLASS_BY_RECORD_TYPE.items():
        raw = next(candidate for candidate in RAW_RECORDS if candidate["type"] == record_type)
        assert type(parse_ok(raw)) is record_class


def test_a_date_only_value_is_midnight_in_jst_and_a_datetime_keeps_its_offset() -> None:
    """Brief 7: date-only values are JST calendar dates."""
    order = parse_as("ORD-5001", OrderRecord)
    assert order.observed_at == datetime.fromisoformat("2024-03-10T00:00:00+09:00")
    visit = parse_as("SVC-610", ServiceLogRecord)
    assert visit.observed_at == datetime.fromisoformat("2026-12-03T14:25:00+09:00")


def test_no_raw_phone_email_or_forbidden_literal_is_left_in_any_record() -> None:
    """Brief 6.6 and INV-7: contact data is tokenized before anything else sees it."""
    dumped = "\n".join(parse_ok(raw).model_dump_json() for raw in RAW_RECORDS)
    for literal in INV7["forbidden_literals"]:
        assert literal not in dumped
    for pattern in INV7["forbidden_patterns"]:
        assert not re.search(pattern, dumped)


def test_profile_phone_and_email_become_tokens() -> None:
    """Plan D-10: [PHONE:<12 letters>] and [EMAIL:<12 letters>]; names and city stay."""
    profile = parse_as("CUST-JP-1042", CustomerProfileRecord)
    assert re.fullmatch(r"\[PHONE:[a-p]{12}\]", profile.phone_token)
    assert re.fullmatch(r"\[EMAIL:[a-p]{12}\]", profile.email_token)
    assert (profile.name, profile.city, profile.occupation) == ("Lukas Weber", "Tokyo", "Designer")


def test_the_same_phone_in_a_chat_of_the_same_customer_gives_the_profile_token() -> None:
    """Plan D-10: one value in any place gives one token per customer."""
    profile = parse_as("CUST-JP-1042", CustomerProfileRecord)
    chat = parse_as("TCK-1500", ChatTranscriptRecord)
    assert profile.phone_token in chat.log
    assert "1234" not in chat.log


def test_foreign_keys_of_the_data_are_kept() -> None:
    """Brief 7.2: most records carry explicit foreign keys; two carry none."""
    replacement = parse_as("ORD-5002", SystemEventRecord)
    assert (replacement.replaces_order_id, replacement.ticket_id) == ("ORD-5001", "TCK-771")
    refund = parse_as("RFD-882", RefundEventRecord)
    assert (refund.return_ticket_id, refund.original_payment_order_id) == ("RTN-101", "ORD-5001")
    assert parse_as("TCK-902", ChatTranscriptRecord).order_id is None
    assert parse_as("RTN-101", ChatTranscriptRecord).order_id is None


def test_an_unknown_record_type_is_an_error() -> None:
    """CLAUDE.md section 3: a business failure is an Err, not an exception."""
    raw: dict[str, object] = {
        "id": "X-1",
        "customer_id": "C-1",
        "date": "2024-01-01",
        "type": "new",
    }
    assert parse_record(raw, REDACTOR) == Err(error=UnknownRecordType())


@pytest.mark.parametrize("type_value", [["order"], {"name": "order"}, 7, None])
def test_a_type_value_that_is_not_a_string_is_an_unknown_type_error(type_value: object) -> None:
    """CLAUDE.md section 3: untrusted JSON gives an Err, never an exception."""
    raw: dict[str, object] = {"id": "X-1", "customer_id": "C-1", "date": "2024-01-01"}
    raw["type"] = type_value
    assert parse_record(raw, REDACTOR) == Err(error=UnknownRecordType())


def test_a_datetime_without_an_offset_is_read_as_jst() -> None:
    """Brief 7: all times are JST (+09:00); a naive time would break later comparisons."""
    raw = {**RAW_BY_ID["ORD-5001"], "date": "2024-03-10T09:30:00"}
    record = parse_ok(raw)
    assert record.observed_at == datetime.fromisoformat("2024-03-10T09:30:00+09:00")


def test_a_missing_field_is_an_error_that_names_the_field_and_never_the_value() -> None:
    """CLAUDE.md section 6: an Err detail holds field paths and error types, not free text."""
    raw: dict[str, object] = {
        "customer_id": "C-1",
        "date": "2024-01-01",
        "type": "order",
        "details": "free text with a private detail",
    }
    match parse_record(raw, REDACTOR):
        case Err(error=InvalidRecord(problems=problems)):
            assert "id" in problems
            assert "private detail" not in problems
        case _:
            raise AssertionError("expected InvalidRecord")


def test_an_unknown_extra_key_is_dropped_and_never_stored() -> None:
    """Brief 3: the hidden variant uses the same schemas; a stray key must not leak text."""
    raw = {**RAW_BY_ID["ORD-5001"], "note": "call 090-1234-5678 about this"}
    dumped = parse_ok(raw).model_dump_json()
    assert "note" not in dumped
    assert "090" not in dumped


def test_a_profile_phone_and_email_in_any_format_always_become_tokens() -> None:
    """Plan D-10: a profile contact value is tokenized as a whole, also a foreign format."""
    raw = {
        **RAW_BY_ID["CUST-JP-1042"],
        "phone": "+49 30 1234567",
        "email": " Odd.Name+Tag@EXAMPLE.org ",
    }
    profile = parse_ok(raw)
    assert type(profile) is CustomerProfileRecord
    assert re.fullmatch(r"\[PHONE:[a-p]{12}\]", profile.phone_token)
    assert re.fullmatch(r"\[EMAIL:[a-p]{12}\]", profile.email_token)


def test_a_contact_value_in_any_text_field_is_tokenized() -> None:
    """CLAUDE.md section 6: never store a raw phone number or email, in any field."""
    raw = {
        **RAW_BY_ID["ORD-5007"],
        "channel": "App 090-1234-5678",
        "beneficiary_name": "Leo leo@example.com",
    }
    dumped = parse_ok(raw).model_dump_json()
    assert "1234" not in dumped
    assert "leo@example.com" not in dumped
    assert "[PHONE:" in dumped
    assert "[EMAIL:" in dumped


def test_the_structural_fields_are_never_changed_by_redaction() -> None:
    """The ID, the customer, the type and the date keep their value, so links stay intact."""
    raw = {**RAW_BY_ID["ORD-5001"], "id": "09012345678"}
    record = parse_ok(raw)
    assert record.id == "09012345678"
