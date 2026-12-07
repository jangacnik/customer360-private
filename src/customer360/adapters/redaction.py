# ======================================================================
# STUDY NOTES (local study branch only, not for main)
# ======================================================================
# WHAT: Redactor: phone/email/secret -> [KIND:<12 letters>] keyed HMAC tokens (per customer), and a
#   last-pass mask to plain [KIND] for writers.
# WHY: CLAUDE.md privacy rules. Canonicalize first (E.164, lowercase email) so every format of one
#   value gives one token. Letters a-p, so a token never contains digits that could look like a
#   phone.
# FITS IN: record parsing, session turns, LLM prompts, trace sink, results.
# ======================================================================

"""Redact phone numbers, emails and secrets into keyed HMAC tokens."""

import hashlib
import hmac
import json
import re
import unicodedata
from collections.abc import Callable

from customer360.domain.vocabulary import PiiKind

TOKEN_LETTER_COUNT = 12
MINIMUM_SECRET_LENGTH = 8
HEX_TO_TOKEN_LETTERS = str.maketrans("0123456789abcdef", "abcdefghijklmnop")

PHONE_SEPARATOR = r"[-.\s\u2010-\u2015\u2212]"
PHONE_DIGIT_WITH_OPTIONAL_GAP = rf"\)?{PHONE_SEPARATOR}{{0,3}}\(?[0-9]"
NATIONAL_DIGIT_COUNT = "9,10"
# NOTE: Japanese numbers only (+81 or leading 0, 9-10 national digits).
# ISSUE: Foreign phone formats are not caught. Fine for this dataset (JP retailer), a known limit.
PHONE_PATTERN = re.compile(
    rf"(?<![0-9+])(?:\+?81|\(?0)(?:{PHONE_DIGIT_WITH_OPTIONAL_GAP}){{{NATIONAL_DIGIT_COUNT}}}(?![0-9])"
)
EMAIL_LOCAL_PART = r"[A-Za-z0-9!#$%&'*+/=?^_`{|}~.-]+"
EMAIL_PATTERN = re.compile(rf"{EMAIL_LOCAL_PART}@[A-Za-z0-9.-]+\.[A-Za-z]{{2,}}")
JAPAN_COUNTRY_CODE = "81"
DOMESTIC_TRUNK_PREFIX = "0"


def canonicalize_phone(phone: str) -> str:
    """E.164 (ITU-T): '090-1234-5678' and '+81 90 1234 5678' both give '+819012345678'."""
    digits = re.sub(r"[^0-9]", "", phone)
    if digits.startswith(DOMESTIC_TRUNK_PREFIX):
        return f"+{JAPAN_COUNTRY_CODE}{digits.removeprefix(DOMESTIC_TRUNK_PREFIX)}"
    return f"+{digits}"


def canonicalize_email(email: str) -> str:
    return email.strip().lower()


class Redactor:
    """Replaces PII with keyed tokens. The token depends only on key, customer and value."""

    def __init__(self, *, hash_key: str, secret_values: tuple[str, ...]) -> None:
        self._hash_key = hash_key.encode("utf-8")
        long_secrets = sorted(
            {secret for secret in secret_values if len(secret) >= MINIMUM_SECRET_LENGTH},
            key=len,
            reverse=True,
        )
        self._secret_pattern = (
            re.compile("|".join(re.escape(secret) for secret in long_secrets))
            if long_secrets
            else None
        )

    def redact_text(self, text: str, customer_id: str) -> str:
        """NFKC first, then secrets, emails and phones become [KIND:<12 letters>]."""

        def make_tokenizer(
            kind: PiiKind, canonicalize: Callable[[str], str]
        ) -> Callable[[re.Match[str]], str]:
            return lambda match: self._make_token(kind, customer_id, canonicalize(match.group(0)))

        return self._replace_pii_and_secrets(
            unicodedata.normalize("NFKC", text),
            secret_replacement=make_tokenizer(PiiKind.SECRET, str),
            email_replacement=make_tokenizer(PiiKind.EMAIL, canonicalize_email),
            phone_replacement=make_tokenizer(PiiKind.PHONE, canonicalize_phone),
        )

    def tokenize_phone(self, phone: str, customer_id: str) -> str:
        """Tokenize a whole phone field in any format, also a foreign one."""
        canonical_phone = canonicalize_phone(unicodedata.normalize("NFKC", phone))
        return self._make_token(PiiKind.PHONE, customer_id, canonical_phone)

    def tokenize_email(self, email: str, customer_id: str) -> str:
        """Tokenize a whole email field in any format."""
        canonical_email = canonicalize_email(unicodedata.normalize("NFKC", email))
        return self._make_token(PiiKind.EMAIL, customer_id, canonical_email)

    # NOTE: Defence in depth: even if earlier redaction missed something, the trace and results
    #   writers mask it.
    def mask_for_writer(self, text: str) -> str:
        """Last pass before a trace or result line: raw PII left over becomes [KIND]."""
        return self._replace_pii_and_secrets(
            unicodedata.normalize("NFKC", text),
            secret_replacement=lambda _secret: f"[{PiiKind.SECRET.value}]",
            email_replacement=lambda _email: f"[{PiiKind.EMAIL.value}]",
            phone_replacement=lambda _phone: f"[{PiiKind.PHONE.value}]",
        )

    def _replace_pii_and_secrets(
        self,
        text: str,
        *,
        secret_replacement: Callable[[re.Match[str]], str],
        email_replacement: Callable[[re.Match[str]], str],
        phone_replacement: Callable[[re.Match[str]], str],
    ) -> str:
        without_secrets = (
            self._secret_pattern.sub(secret_replacement, text) if self._secret_pattern else text
        )
        without_emails = EMAIL_PATTERN.sub(email_replacement, without_secrets)
        return PHONE_PATTERN.sub(phone_replacement, without_emails)

    def _make_token(self, kind: PiiKind, customer_id: str, canonical_value: str) -> str:
        message = json.dumps([customer_id, canonical_value]).encode("utf-8")
        digest = hmac.new(self._hash_key, message, hashlib.sha256).hexdigest()
        letters = digest[:TOKEN_LETTER_COUNT].translate(HEX_TO_TOKEN_LETTERS)
        return f"[{kind.value}:{letters}]"
