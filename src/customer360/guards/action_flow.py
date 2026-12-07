# ======================================================================
# STUDY NOTES (local study branch only, not for main)
# ======================================================================
# WHAT: decide_and_execute_actions: parse -> resolve -> guard -> execute only on ALLOW -> executor
#   span.
# FITS IN: called by retrieval/query_service.py in EXECUTE_ACTION mode only.
# ======================================================================

"""EXECUTE_ACTION flow: parse, resolve, guard, then execute only when all actions are allowed.

Execution is atomic (brief 6.5): the executor sees the actions only for an ALLOW verdict.
"""

from collections.abc import Sequence
from typing import assert_never

from customer360.adapters.clock import Clock
from customer360.adapters.llm import LlmError
from customer360.domain.contract.actions import ActionRequest, ExecutedAction
from customer360.domain.contract.base import ContractModel
from customer360.domain.contract.guard import GuardResult
from customer360.domain.contract.traits import TraitRecord
from customer360.domain.result import Err, Ok, Result
from customer360.domain.session import SessionTurn
from customer360.domain.span import Span, SpanSink, TraceId, new_span_id
from customer360.domain.vocabulary import SpanKind, Verdict
from customer360.executor.mock_executor import MockActionExecutor
from customer360.guards.action_parser import ActionParser
from customer360.guards.action_resolution import resolve_actions
from customer360.guards.pipeline import GuardPipeline, build_guard_result
from customer360.retrieval.snapshot import CustomerSnapshot

UNRESOLVED_RATIONALE = "The request lacks a detail that an action needs."


class ActionOutcome(ContractModel):
    proposed_actions: tuple[ActionRequest, ...]
    executed_actions: tuple[ExecutedAction, ...]
    guard: GuardResult
    parse_llm_calls: int
    guard_llm_calls: int
    tokens_used: int


class ActionFlow:
    def __init__(
        self,
        *,
        parser: ActionParser,
        pipeline: GuardPipeline,
        executor: MockActionExecutor,
        trace_sink: SpanSink,
        clock: Clock,
    ) -> None:
        self._parser = parser
        self._pipeline = pipeline
        self._executor = executor
        self._trace_sink = trace_sink
        self._clock = clock

    async def decide_and_execute_actions(
        self,
        customer_id: str,
        question: str,
        snapshot: CustomerSnapshot,
        traits: Sequence[TraitRecord],
        session_turns: Sequence[SessionTurn],
        active_session_id: str | None,
        trace_id: TraceId,
    ) -> Result[ActionOutcome, LlmError]:
        parsed_outcome = await self._parser.parse(customer_id, question, session_turns, trace_id)
        match parsed_outcome:
            case Err(error=parse_error):
                return Err(error=parse_error)
            case Ok(value=parsed):
                pass
            case _:
                assert_never(parsed_outcome)
        resolved = resolve_actions(
            customer_id, parsed.actions, snapshot, traits, session_turns, active_session_id
        )
        match resolved:
            case Err():
                return Ok(
                    value=ActionOutcome(
                        proposed_actions=(),
                        executed_actions=(),
                        guard=build_guard_result(
                            Verdict.NEEDS_HUMAN_APPROVAL, True, None, (), UNRESOLVED_RATIONALE
                        ),
                        parse_llm_calls=1,
                        guard_llm_calls=0,
                        tokens_used=parsed.tokens_used,
                    )
                )
            case Ok(value=actions):
                pass
            case _:
                assert_never(resolved)
        report = await self._pipeline.build_guard_report(
            customer_id, question, actions, snapshot, traits, session_turns, trace_id
        )
        executed = ()
        # NOTE: The ONLY place that executes. Brief 6.5 atomicity: all actions run or none (the
        #   request verdict is the worst action verdict).
        if report.guard.verdict == Verdict.ALLOW and actions:
            executed = self._executor.execute(actions)
            self._write_executor_span(trace_id, customer_id, executed)
        return Ok(
            value=ActionOutcome(
                proposed_actions=actions,
                executed_actions=executed,
                guard=report.guard,
                parse_llm_calls=1,
                guard_llm_calls=report.guard_llm_calls,
                tokens_used=parsed.tokens_used + report.tokens_used,
            )
        )

    def _write_executor_span(
        self, trace_id: TraceId, customer_id: str, executed: Sequence[ExecutedAction]
    ) -> None:
        self._trace_sink.write(
            Span(
                trace_id=trace_id,
                span_id=new_span_id(),
                name=SpanKind.EXECUTOR,
                start_time=self._clock.now(),
                duration_ms=0,
                attributes={
                    "customer_id": customer_id,
                    "executed_count": len(executed),
                    "replayed_count": sum(1 for action in executed if action.replayed),
                },
            )
        )
