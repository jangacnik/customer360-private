# ======================================================================
# STUDY NOTES (local study branch only, not for main)
# ======================================================================
# WHAT: Guard output (brief 5.4): one ActionResult per action, plus the request-level GuardResult.
# FITS IN: built in guards/pipeline.py; returned inside Query360Result.guard.
# ======================================================================

"""Guard verdicts per action and for the whole request (brief 5.4, 6.5)."""

from customer360.domain.contract.base import ContractModel
from customer360.domain.vocabulary import ActionType, ApprovalCode, Verdict, ViolationCode


class ActionResult(ContractModel):
    action_id: str
    action_type: ActionType
    verdict: Verdict
    violation_codes: tuple[ViolationCode, ...]
    approval_reasons: tuple[ApprovalCode, ...]


class GuardResult(ContractModel):
    verdict: Verdict
    deterministic_checks_passed: bool
    guard_model_used: str | None
    violation_codes: tuple[ViolationCode, ...]
    approval_reasons: tuple[ApprovalCode, ...]
    action_results: tuple[ActionResult, ...]
    rationale: str
