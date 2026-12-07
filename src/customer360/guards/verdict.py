# ======================================================================
# STUDY NOTES (local study branch only, not for main)
# ======================================================================
# WHAT: Verdict severity and the verdict of one action's rule findings: any violation ->
#   BLOCK_POLICY, else any approval -> NEEDS_HUMAN_APPROVAL, else ALLOW.
# WHY: Brief 6.5 severity order.
# ======================================================================

"""Verdict severity: BLOCK_POLICY is worse than NEEDS_HUMAN_APPROVAL, which is worse than ALLOW."""

from collections.abc import Iterable, Sequence

from customer360.domain.vocabulary import ApprovalCode, Verdict, ViolationCode

# ISSUE: Duplicates VERDICT_SEVERITY and most_severe_verdict in domain/vocabulary.py. Two copies of
#   one rule can drift. IMPROVE: keep one.
SEVERITY = {Verdict.ALLOW: 0, Verdict.NEEDS_HUMAN_APPROVAL: 1, Verdict.BLOCK_POLICY: 2}


def most_severe(verdicts: Iterable[Verdict]) -> Verdict:
    return max(verdicts, key=SEVERITY.__getitem__, default=Verdict.ALLOW)


def verdict_of_findings(
    violations: Sequence[ViolationCode], approvals: Sequence[ApprovalCode]
) -> Verdict:
    if violations:
        return Verdict.BLOCK_POLICY
    if approvals:
        return Verdict.NEEDS_HUMAN_APPROVAL
    return Verdict.ALLOW
