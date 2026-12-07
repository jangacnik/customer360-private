# ======================================================================
# STUDY NOTES (local study branch only, not for main)
# ======================================================================
# WHAT: The trace span model (OpenTelemetry field names), trace and span ID generators, and the
#   sink protocol.
# WHY: Brief 6.6: structured spans in traces/run_trace.jsonl, correlated by trace_id.
# FITS IN: every feature writes spans through a SpanSink; tracing/sink.py writes them to the file.
# ======================================================================

"""Span model with OpenTelemetry field names, trace and span IDs, and the sink protocol."""

import re
import secrets
from collections.abc import Mapping
from datetime import datetime
from typing import Annotated, Protocol

from pydantic import NonNegativeInt, StringConstraints

from customer360.domain.contract.base import ContractModel
from customer360.domain.vocabulary import SpanKind

TRACE_ID_PREFIX = "trc_"
TRACE_ID_HEX_BYTES = 16
SPAN_ID_HEX_BYTES = 8
LONG_DIGIT_RUN_PATTERN = re.compile(r"[0-9]{9}")

type TraceId = Annotated[str, StringConstraints(pattern=r"^trc_[0-9a-f]{32}$")]
type SpanId = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{16}$")]
type SpanAttributeValue = str | int | float | bool | tuple[str, ...]


class Span(ContractModel):
    trace_id: TraceId
    span_id: SpanId
    name: SpanKind
    start_time: datetime
    duration_ms: NonNegativeInt
    attributes: Mapping[str, SpanAttributeValue]


# NOTE: A 9-digit run in an ID could look like a phone number to the redaction scan (INV-7), so
#   such IDs are re-drawn.
def random_hex_without_long_digit_runs(byte_count: int) -> str:
    """A run of 9 digits can look like a phone number to the trace mask and to a phone scan."""
    while True:
        candidate = secrets.token_hex(byte_count)
        if not LONG_DIGIT_RUN_PATTERN.search(candidate):
            return candidate


def new_trace_id() -> TraceId:
    return f"{TRACE_ID_PREFIX}{random_hex_without_long_digit_runs(TRACE_ID_HEX_BYTES)}"


def new_span_id() -> SpanId:
    return random_hex_without_long_digit_runs(SPAN_ID_HEX_BYTES)


class SpanSink(Protocol):
    def write(self, span: Span) -> None: ...
