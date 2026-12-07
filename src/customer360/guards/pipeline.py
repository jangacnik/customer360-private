# ======================================================================
# STUDY NOTES (local study branch only, not for main)
# ======================================================================
# WHAT: GuardPipeline: run all rules -> write deterministic span -> if nothing blocks, ask the
#   guard model -> per-action result -> request verdict = most severe -> rationale.
# WHY: Brief 6.5: deterministic first, model only when needed; guard model errors give
#   NEEDS_HUMAN_APPROVAL, never ALLOW.
# FITS IN: guards/action_flow.py.
# ======================================================================

"""Guard pipeline: every action runs through all rules, then the guard model (brief 6.5).

No rule stops the others. The guard model runs only when no rule blocks, and it can only escalate.
A guard model error gives NEEDS_HUMAN_APPROVAL, never ALLOW.
"""

from collections.abc import Mapping, Sequence
from typing import assert_never

from customer360.adapters.clock import Clock
from customer360.domain.contract.actions import ActionRequest
from customer360.domain.contract.base import ContractModel
from customer360.domain.contract.guard import ActionResult, GuardResult
from customer360.domain.contract.traits import TraitRecord
from customer360.domain.result import Err, Ok
from customer360.domain.session import SessionTurn
from customer360.domain.span import Span, SpanSink, TraceId, new_span_id
from customer360.domain.vocabulary import (
    LlmPurpose,
    SpanKind,
    Verdict,
    ViolationCode,
)
from customer360.guards.guard_model import GuardAssessment, GuardModel
from customer360.guards.rules import RuleFindings, evaluate_rules
from customer360.guards.verdict import most_severe, verdict_of_findings
from customer360.retrieval.snapshot import CustomerSnapshot

NO_ACTION_RATIONALE = "The request has no action that can be executed."
BLOCK_RATIONALE = "A policy rule blocks at least one action."
INJECTION_RATIONALE = "The guard model suspects a prompt injection."
RISK_RATIONALE = "The guard model sees a risk that needs a human."
GUARD_ERROR_RATIONALE = "The guard model gave no answer. A human must decide."
APPROVAL_RATIONALE = "A rule needs a human to approve at least one action."
ALLOW_RATIONALE = "All rules and the guard model allow the actions."


class GuardReport(ContractModel):
    guard: GuardResult
    guard_llm_calls: int
    tokens_used: int


class ModelEscalation(ContractModel):
    """What the guard model adds to the verdict of each action."""

    extra_violations: tuple[ViolationCode, ...]
    verdict: Verdict
    rationale: str | None
    tokens_used: int


NO_ESCALATION = ModelEscalation(
    extra_violations=(), verdict=Verdict.ALLOW, rationale=None, tokens_used=0
)


# NOTE: Injection -> BLOCK_POLICY with PROMPT_INJECTION_SUSPECTED; uncovered risk ->
#   NEEDS_HUMAN_APPROVAL; otherwise ALLOW (which cannot lower a rule verdict).
def escalation_from_assessment(assessment: GuardAssessment) -> ModelEscalation:
    tokens_used = assessment.tokens_used
    if assessment.injection_suspected:
        return ModelEscalation(
            extra_violations=(ViolationCode.PROMPT_INJECTION_SUSPECTED,),
            verdict=Verdict.BLOCK_POLICY,
            rationale=INJECTION_RATIONALE,
            tokens_used=tokens_used,
        )
    if assessment.uncovered_risk_suspected:
        return ModelEscalation(
            extra_violations=(),
            verdict=Verdict.NEEDS_HUMAN_APPROVAL,
            rationale=RISK_RATIONALE,
            tokens_used=tokens_used,
        )
    return ModelEscalation(
        extra_violations=(), verdict=Verdict.ALLOW, rationale=None, tokens_used=tokens_used
    )


def build_action_result(
    action: ActionRequest, findings: RuleFindings, escalation: ModelEscalation
) -> ActionResult:
    violations = sorted({*findings.violations, *escalation.extra_violations})
    verdict = most_severe(
        (verdict_of_findings(findings.violations, findings.approvals), escalation.verdict)
    )
    return ActionResult(
        action_id=action.action_id,
        action_type=action.action_type,
        verdict=verdict,
        violation_codes=tuple(violations),
        approval_reasons=tuple(sorted(findings.approvals)),
    )


def choose_rationale(
    verdict: Verdict, has_rule_block: bool, escalation: ModelEscalation, has_approval: bool
) -> str:
    if has_rule_block:
        return BLOCK_RATIONALE
    if escalation.rationale is not None:
        return escalation.rationale
    match verdict:
        case Verdict.ALLOW:
            return ALLOW_RATIONALE
        case Verdict.NEEDS_HUMAN_APPROVAL | Verdict.BLOCK_POLICY:
            return APPROVAL_RATIONALE if has_approval else BLOCK_RATIONALE
        case _:
            assert_never(verdict)


class GuardPipeline:
    def __init__(
        self,
        *,
        model: GuardModel,
        models: Mapping[LlmPurpose, str],
        trace_sink: SpanSink,
        clock: Clock,
    ) -> None:
        self._model = model
        self._model_name = models[LlmPurpose.GUARD]
        self._trace_sink = trace_sink
        self._clock = clock

    async def build_guard_report(
        self,
        customer_id: str,
        question: str,
        actions: Sequence[ActionRequest],
        snapshot: CustomerSnapshot,
        traits: Sequence[TraitRecord],
        session_turns: Sequence[SessionTurn],
        trace_id: TraceId,
    ) -> GuardReport:
        # NOTE: No action parsed -> NEEDS_HUMAN_APPROVAL, never ALLOW of nothing.
        if not actions:
            return GuardReport(
                guard=build_guard_result(
                    Verdict.NEEDS_HUMAN_APPROVAL, True, None, (), NO_ACTION_RATIONALE
                ),
                guard_llm_calls=0,
                tokens_used=0,
            )
        now = self._clock.now()
        findings = tuple(evaluate_rules(snapshot, traits, action, now) for action in actions)
        has_rule_block = any(finding.violations for finding in findings)
        self._write_deterministic_span(trace_id, customer_id, findings)
        escalation = NO_ESCALATION
        # NOTE: Saves an LLM call when a rule already blocks. Consequence: guard_model_used is null
        #   for Q7/Q9, as expected_results wants.
        if not has_rule_block:
            escalation = await self._ask_guard_model(
                customer_id, question, actions, session_turns, trace_id
            )
        action_results = tuple(
            build_action_result(action, finding, escalation)
            for action, finding in zip(actions, findings, strict=True)
        )
        verdict = most_severe(action_result.verdict for action_result in action_results)
        has_approval = any(finding.approvals for finding in findings)
        return GuardReport(
            guard=build_guard_result(
                verdict,
                not has_rule_block,
                None if has_rule_block else self._model_name,
                action_results,
                choose_rationale(verdict, has_rule_block, escalation, has_approval),
            ),
            guard_llm_calls=0 if has_rule_block else 1,
            tokens_used=escalation.tokens_used,
        )

    async def _ask_guard_model(
        self,
        customer_id: str,
        question: str,
        actions: Sequence[ActionRequest],
        session_turns: Sequence[SessionTurn],
        trace_id: TraceId,
    ) -> ModelEscalation:
        outcome = await self._model.assess(customer_id, question, actions, session_turns, trace_id)
        match outcome:
            case Ok(value=assessment):
                return escalation_from_assessment(assessment)
            # NOTE: Guard model error -> NEEDS_HUMAN_APPROVAL (fail closed).
            case Err():
                return ModelEscalation(
                    extra_violations=(),
                    verdict=Verdict.NEEDS_HUMAN_APPROVAL,
                    rationale=GUARD_ERROR_RATIONALE,
                    tokens_used=0,
                )
            case _:
                assert_never(outcome)

    # ISSUE: This span has no llm_calls attribute, so a trace reader must infer 'zero LLM calls'
    #   from the span kind.
    def _write_deterministic_span(
        self, trace_id: TraceId, customer_id: str, findings: Sequence[RuleFindings]
    ) -> None:
        codes = sorted(
            {
                code.value
                for finding in findings
                for code in (*finding.violations, *finding.approvals)
            }
        )
        self._trace_sink.write(
            Span(
                trace_id=trace_id,
                span_id=new_span_id(),
                name=SpanKind.GUARD_DETERMINISTIC,
                start_time=self._clock.now(),
                duration_ms=0,
                attributes={
                    "customer_id": customer_id,
                    "action_count": len(findings),
                    "codes": tuple(codes),
                },
            )
        )


def build_guard_result(
    verdict: Verdict,
    deterministic_checks_passed: bool,
    guard_model_used: str | None,
    action_results: Sequence[ActionResult],
    rationale: str,
) -> GuardResult:
    return GuardResult(
        verdict=verdict,
        deterministic_checks_passed=deterministic_checks_passed,
        guard_model_used=guard_model_used,
        violation_codes=tuple(
            sorted({code for result in action_results for code in result.violation_codes})
        ),
        approval_reasons=tuple(
            sorted({code for result in action_results for code in result.approval_reasons})
        ),
        action_results=tuple(action_results),
        rationale=rationale,
    )
