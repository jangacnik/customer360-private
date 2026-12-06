"""Fakes for the LLM client tests: a scripted transport, a recording sink and a recording sleep."""

from collections.abc import Sequence
from datetime import datetime
from typing import cast

from pydantic import BaseModel

from customer360.adapters.clock import FixedClock
from customer360.adapters.llm import (
    LlmMessage,
    LlmTransport,
    StructuredLlmClient,
    TransportOutcome,
)
from customer360.adapters.redaction import Redactor
from customer360.domain.span import Span
from customer360.domain.vocabulary import LlmPurpose

STEP_TIME = datetime.fromisoformat("2026-12-03T14:12:00+09:00")
MODELS = {purpose: f"model-for-{purpose.value}" for purpose in LlmPurpose}


class ScriptedTransport:
    def __init__(self, outcomes: Sequence[object]) -> None:
        self._outcomes = list(outcomes)
        self.calls: list[tuple[str, tuple[LlmMessage, ...]]] = []

    async def call[ValueType: BaseModel](
        self, *, model: str, messages: tuple[LlmMessage, ...], output_type: type[ValueType]
    ) -> TransportOutcome[ValueType]:
        self.calls.append((model, messages))
        return cast("TransportOutcome[ValueType]", self._outcomes.pop(0))


class RecordingSink:
    def __init__(self) -> None:
        self.spans: list[Span] = []

    def write(self, span: Span) -> None:
        self.spans.append(span)


class RecordingSleep:
    def __init__(self) -> None:
        self.delays: list[float] = []

    async def __call__(self, seconds: float) -> None:
        self.delays.append(seconds)


def make_client_with_transport(
    transport: LlmTransport,
) -> tuple[StructuredLlmClient, RecordingSink, RecordingSleep]:
    sink, sleep = RecordingSink(), RecordingSleep()
    client = StructuredLlmClient(
        transport=transport,
        models=MODELS,
        trace_sink=sink,
        clock=FixedClock(STEP_TIME),
        sleep=sleep,
        redactor=Redactor(hash_key="test-hash-key", secret_values=()),
    )
    return client, sink, sleep


def make_client(
    outcomes: Sequence[object],
) -> tuple[StructuredLlmClient, ScriptedTransport, RecordingSink, RecordingSleep]:
    transport = ScriptedTransport(outcomes)
    client, sink, sleep = make_client_with_transport(transport)
    return client, transport, sink, sleep
