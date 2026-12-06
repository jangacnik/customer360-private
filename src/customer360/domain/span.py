"""Span model with OpenTelemetry field names, trace and span IDs, and the sink protocol."""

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


def new_trace_id() -> TraceId:
    return f"{TRACE_ID_PREFIX}{secrets.token_hex(TRACE_ID_HEX_BYTES)}"


def new_span_id() -> SpanId:
    return secrets.token_hex(SPAN_ID_HEX_BYTES)


class SpanSink(Protocol):
    def write(self, span: Span) -> None: ...
