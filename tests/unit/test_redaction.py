"""Redaction: keyed PII tokens and the final writer mask (brief 6.6, INV-7, plan D-10)."""

import re
from pathlib import Path

import pytest
import yaml
from hypothesis import given
from hypothesis import strategies as strategy

from customer360.adapters.redaction import Redactor

HASH_KEY = "test-hash-key-not-a-secret"
API_KEY_VALUE = "test-api-key"
TOKEN_PATTERN = re.compile(r"\[(PHONE|EMAIL|SECRET):[a-p]{12}\]")
UNICODE_HYPHEN = "\N{HYPHEN}"


def load_inv7_patterns() -> tuple[re.Pattern[str], ...]:
    expected = yaml.safe_load(Path("data/expected_results.yaml").read_text(encoding="utf-8"))
    inv7 = next(check for check in expected["invariants"] if check["id"] == "INV-7")
    return tuple(re.compile(pattern) for pattern in inv7["expect"]["forbidden_patterns"])


INV7_PATTERNS = load_inv7_patterns()


def make_redactor() -> Redactor:
    return Redactor(hash_key=HASH_KEY, secret_values=(API_KEY_VALUE,))


def tokens_in(text: str) -> list[str]:
    return [match.group(0) for match in TOKEN_PATTERN.finditer(text)]


separator_run_strategy = strategy.text(alphabet=["-", " ", ".", UNICODE_HYPHEN], max_size=3)
letters_before_number_strategy = strategy.text(
    alphabet=strategy.characters(categories=["Lu", "Ll", "Lo"]), max_size=3
)


@strategy.composite
def japanese_phone_numbers(draw: strategy.DrawFn) -> str:
    """MIC numbering plan: 0 + 9 digits (fixed line) or 0 + 10 digits (mobile, IP), any grouping."""
    national_digits = draw(strategy.from_regex(r"[1-9][0-9]{8,9}", fullmatch=True))
    first_cut = draw(strategy.integers(min_value=1, max_value=4))
    second_cut = draw(
        strategy.integers(min_value=first_cut + 1, max_value=len(national_digits) - 1)
    )
    separator = draw(separator_run_strategy)
    groups = (
        national_digits[:first_cut],
        national_digits[first_cut:second_cut],
        national_digits[second_cut:],
    )
    prefix = f"+81{separator}" if draw(strategy.booleans()) else "0"
    return prefix + separator.join(groups)


def test_phone_in_text_becomes_a_phone_token() -> None:
    """Brief 6.6: redact phone numbers; plan D-10: keyed token, no raw digits."""
    redacted = make_redactor().redact_text("Call me on 090-1234-5678 please.", "CUST-A")
    assert "1234" not in redacted
    assert re.search(r"\[PHONE:[a-p]{12}\]", redacted)


def test_one_phone_in_any_format_gives_one_token_for_one_customer() -> None:
    """Plan D-10: canonical E.164 before the HMAC."""
    redactor = make_redactor()
    formats = (
        "090-1234-5678",
        "+81 90 1234 5678",
        "+81-90-1234-5678",
        "(090) 1234.5678",
        "０９０‐１２３４‐５６７８",  # noqa: RUF001  # as a Japanese IME types it
    )
    token_sets = {tuple(tokens_in(redactor.redact_text(phone, "CUST-A"))) for phone in formats}
    assert len(token_sets) == 1


@pytest.mark.parametrize(
    "phone",
    [
        "045-123-4567",
        "0123-45-6789",
        "0120-123-456",
        "0800-123-4567",
        "050-1234-5678",
        "+81 45 123 4567",
        "(045) 123-4567",
    ],
)
def test_fixed_line_ip_and_toll_free_numbers_become_phone_tokens(phone: str) -> None:
    """Brief 6.6 and MIC numbering plan: every Japanese grouping is a phone number."""
    redacted = make_redactor().redact_text(f"call {phone} today", "CUST-A")
    assert re.fullmatch(r"call \[PHONE:[a-p]{12}\] today", redacted)


@pytest.mark.parametrize(
    "text",
    [
        "電話090-1234-5678",
        "携帯は090-1234-5678です",
        "tel090-1234-5678",
        "090 - 1234 - 5678",
        "090--1234--5678",
    ],
)
def test_phone_after_letters_or_with_separator_runs_becomes_one_token(text: str) -> None:
    """Brief 6.6: Japanese chat text often has no space before a number."""
    redacted = make_redactor().redact_text(text, "CUST-A")
    assert len(tokens_in(redacted)) == 1
    assert not any(character.isdigit() for character in redacted)


def test_one_fixed_line_in_any_grouping_gives_one_token() -> None:
    """Plan D-10: E.164 canonical form ignores the grouping."""
    redactor = make_redactor()
    formats = ("045-123-4567", "0451234567", "+81-45-123-4567", "045 1234 567")
    token_sets = {tuple(tokens_in(redactor.redact_text(phone, "CUST-A"))) for phone in formats}
    assert len(token_sets) == 1


@pytest.mark.parametrize(
    "text",
    ["code 123-4567", "ref 0901234567812", "id 12345678901", "date 2026-01-15", "n 012345678"],
)
def test_digit_runs_outside_the_numbering_plan_stay_unchanged(text: str) -> None:
    """MIC numbering plan: only 0 + 9 or 10 digits (or +81 + 9 or 10 digits) is a phone number."""
    assert make_redactor().redact_text(text, "CUST-A") == text


def test_same_phone_for_two_customers_gives_two_tokens() -> None:
    """Plan D-10 and AGENT_LOG A1: the token is scoped to the customer."""
    redactor = make_redactor()
    token_a = tokens_in(redactor.redact_text("090-1234-5678", "CUST-A"))
    token_b = tokens_in(redactor.redact_text("090-1234-5678", "CUST-B"))
    assert token_a != token_b


def test_different_hash_key_gives_a_different_token() -> None:
    """Plan D-10: the token is keyed; an unkeyed hash of a phone number is easy to guess."""
    first = Redactor(hash_key=HASH_KEY, secret_values=()).redact_text("090-1234-5678", "CUST-A")
    second = Redactor(hash_key="other-test-key", secret_values=()).redact_text(
        "090-1234-5678", "CUST-A"
    )
    assert first != second


def test_email_is_tokenized_case_insensitive_and_full_width_safe() -> None:
    """Brief 6.6: redact emails; plan D-10: NFKC, trimmed, lowercase."""
    redactor = make_redactor()
    plain = tokens_in(redactor.redact_text("mail: Person.Name@Example.com", "CUST-A"))
    full_width = tokens_in(
        redactor.redact_text("mail: person.name＠example.com", "CUST-A")  # noqa: RUF001
    )
    assert plain == full_width
    assert plain[0].startswith("[EMAIL:")


@pytest.mark.parametrize(
    "email", ["o'brien@example.com", "first.last+tag@example.co.jp", "a!b#c$d&e@example.com"]
)
def test_email_with_rfc5322_atom_characters_is_one_token(email: str) -> None:
    """RFC 5322 dot-atom: the whole address becomes one token, no raw part stays."""
    redacted = make_redactor().redact_text(f"mail {email} now", "CUST-A")
    assert re.fullmatch(r"mail \[EMAIL:[a-p]{12}\] now", redacted)


def test_secret_value_is_tokenized() -> None:
    """Brief 6.6 and INV-7: values of *_API_KEY variables never appear."""
    redacted = make_redactor().redact_text(f"key is {API_KEY_VALUE}", "CUST-A")
    assert API_KEY_VALUE not in redacted
    assert "[SECRET:" in redacted


def test_business_values_stay_unchanged() -> None:
    """Brief 6.2 and 7: amounts, PD, IDs and dates are not PII."""
    text = "ORD-1234 on 2026-01-15: ¥13,000 refunded, PD 60mm, SKU AB1234-1A."
    assert make_redactor().redact_text(text, "CUST-A") == text


def test_mask_for_writers_uses_plain_labels_and_keeps_tokens() -> None:
    """CLAUDE.md section 6: the last writer pass masks without a customer context."""
    redactor = make_redactor()
    tokenized = redactor.redact_text("090-1234-5678", "CUST-A")
    masked = redactor.mask_for_writer(f"{tokenized} or a@b.co or 03-1234-5678 or {API_KEY_VALUE}")
    assert tokenized in masked
    assert "[EMAIL]" in masked
    assert "[PHONE]" in masked
    assert "[SECRET]" in masked


@given(
    customer_id=strategy.text(min_size=1, max_size=20),
    letters_before=letters_before_number_strategy,
    phone=japanese_phone_numbers(),
)
def test_redacted_phone_leaves_no_digit_and_no_inv7_match(
    customer_id: str, letters_before: str, phone: str
) -> None:
    """INV-7 and MIC numbering plan: no phone digit survives, also after Japanese text."""
    redacted = make_redactor().redact_text(f"phone {letters_before}{phone} end", customer_id)
    assert not any(character.isdigit() for character in redacted)
    assert not any(pattern.search(redacted) for pattern in INV7_PATTERNS)


@given(
    customer_id=strategy.text(min_size=1, max_size=20),
    phone=japanese_phone_numbers(),
    email=strategy.emails(),
)
def test_redaction_is_deterministic_across_instances(
    customer_id: str, phone: str, email: str
) -> None:
    """Plan D-10: a token depends only on key, customer and value, so ingest and query match."""
    text = f"phone {phone} mail {email}"
    first = Redactor(hash_key=HASH_KEY, secret_values=()).redact_text(text, customer_id)
    second = Redactor(hash_key=HASH_KEY, secret_values=()).redact_text(text, customer_id)
    assert first == second


def test_tokenize_phone_gives_the_same_token_as_a_phone_inside_text() -> None:
    """Plan D-10: one value, one token per customer, whether it stands alone or sits in text."""
    redactor = make_redactor()
    in_text = tokens_in(redactor.redact_text("call 090-1234-5678 now", "CUST-A"))
    assert in_text == [redactor.tokenize_phone("+81 90 1234 5678", "CUST-A")]


def test_tokenize_phone_and_email_accept_any_format() -> None:
    """Plan D-10: a contact field is tokenized as a whole, also a foreign number."""
    redactor = make_redactor()
    foreign = redactor.tokenize_phone("+49 30 1234567", "CUST-A")
    assert re.fullmatch(r"\[PHONE:[a-p]{12}\]", foreign)
    assert redactor.tokenize_email(" Odd@Example.ORG ", "CUST-A") == redactor.tokenize_email(
        "odd@example.org", "CUST-A"
    )
