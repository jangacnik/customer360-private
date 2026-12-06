"""Append masked spans to the trace file the runner names."""

from pathlib import Path
from typing import Protocol

from customer360.adapters.redaction import Redactor
from customer360.tracing.spans import Span


class SpanSink(Protocol):
    def write(self, span: Span) -> None: ...


class JsonlTraceSink:
    def __init__(self, trace_path: Path, redactor: Redactor) -> None:
        self._trace_path = trace_path
        self._redactor = redactor

    def write(self, span: Span) -> None:
        masked_line = self._redactor.mask_for_writer(span.model_dump_json())
        # STATE EDGE: the trace file is the append-only output of one run.
        with self._trace_path.open("a", encoding="utf-8") as trace_file:
            trace_file.write(f"{masked_line}\n")
