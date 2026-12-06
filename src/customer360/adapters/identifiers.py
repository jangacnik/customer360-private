"""A caller ID reaches keys, spans and logs, so it must be a plain ID without personal data."""

import re

from customer360.adapters.redaction import Redactor

IDENTIFIER_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")


def are_plain_identifiers(redactor: Redactor, customer_id: str, *identifiers: str) -> bool:
    """A plain ID has no space and no phone or email shape, and the redaction does not change it."""
    return all(
        IDENTIFIER_PATTERN.fullmatch(identifier) is not None
        and redactor.redact_text(identifier, customer_id) == identifier
        for identifier in (customer_id, *identifiers)
    )
