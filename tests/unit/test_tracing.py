"""Trace spans and the JSONL trace file (brief 6.6, INV-7)."""

import json
import re
from datetime import datetime
from pathlib import Path

import pytest
from pydantic import ValidationError

from customer360.adapters.redaction import Redactor
from customer360.domain.span import Span, new_span_id, new_trace_id
from customer360.domain.vocabulary import SpanKind
from customer360.tracing.sink import JsonlTraceSink

STEP_TIME = datetime.fromisoformat("2026-12-03T14:12:00+09:00")


def make_span(trace_id: str, attributes: dict[str, str | int]) -> Span:
    return Span(
        trace_id=trace_id,
        span_id=new_span_id(),
        name=SpanKind.RETRIEVAL,
        start_time=STEP_TIME,
        duration_ms=12,
        attributes=attributes,
    )


def read_lines(path: Path) -> list[dict[str, object]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def test_trace_id_is_trc_and_32_lowercase_hex() -> None:
    """Brief 5.4 example and DESIGN.md section 7: trc_ and 32 hex characters."""
    first, second = new_trace_id(), new_trace_id()
    assert re.fullmatch(r"trc_[0-9a-f]{32}", first)
    assert first != second


def test_span_id_is_16_lowercase_hex() -> None:
    """DESIGN.md section 7: OpenTelemetry span ID format."""
    assert re.fullmatch(r"[0-9a-f]{16}", new_span_id())


def test_span_dumps_open_telemetry_field_names() -> None:
    """Brief 6.6: structured spans; DESIGN.md section 7: OpenTelemetry field names."""
    dumped = make_span(new_trace_id(), {"customer_id": "CUST-A"}).model_dump(mode="json")
    assert set(dumped) == {
        "trace_id",
        "span_id",
        "name",
        "start_time",
        "duration_ms",
        "attributes",
    }
    assert dumped["name"] == "retrieval"
    assert dumped["start_time"] == "2026-12-03T14:12:00+09:00"


def test_span_rejects_a_bad_trace_id_and_is_frozen() -> None:
    """CLAUDE.md section 6: a trace_id is trc_ and 32 lowercase hex characters."""
    with pytest.raises(ValidationError):
        make_span("trace-1", {})
    span = make_span(new_trace_id(), {})
    with pytest.raises(ValidationError):
        span.duration_ms = 0  # type: ignore[misc]  # the test proves that assignment fails


def test_sink_appends_one_json_line_per_span(tmp_path: Path) -> None:
    """Brief 6.6: spans of one query share a trace_id in traces/run_trace.jsonl."""
    trace_path = tmp_path / "run_trace.jsonl"
    sink = JsonlTraceSink(trace_path, Redactor(hash_key="key", secret_values=()))
    trace_id = new_trace_id()
    sink.write(make_span(trace_id, {"customer_id": "CUST-A"}))
    sink.write(make_span(trace_id, {"customer_id": "CUST-A"}))
    lines = read_lines(trace_path)
    assert len(lines) == 2
    assert {line["trace_id"] for line in lines} == {trace_id}


def test_sink_masks_each_line_before_writing(tmp_path: Path) -> None:
    """Brief 6.6 and INV-7: the trace writer runs the final mask (variants: test_redaction.py)."""
    trace_path = tmp_path / "run_trace.jsonl"
    sink = JsonlTraceSink(trace_path, Redactor(hash_key="key", secret_values=()))
    sink.write(make_span(new_trace_id(), {"leak": "090-1234-5678"}))
    written = trace_path.read_text(encoding="utf-8")
    assert "090-1234-5678" not in written
    assert "[PHONE]" in written


def test_generated_ids_never_hold_a_run_of_9_digits(monkeypatch: pytest.MonkeyPatch) -> None:
    """INV-7: a random ID must not look like a phone number to the final mask or the scan."""
    draws = iter(["0" * 32, "0123456789" + "a" * 22, "ab12" * 8])

    def draw_next_hex(_byte_count: int) -> str:
        return next(draws)

    monkeypatch.setattr("customer360.domain.span.secrets.token_hex", draw_next_hex)
    assert new_trace_id() == "trc_" + "ab12" * 8
