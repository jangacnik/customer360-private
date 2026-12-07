# ======================================================================
# STUDY NOTES (local study branch only, not for main)
# ======================================================================
# WHAT: recommended_next_step claims: IN_STORE_EYE_TEST when no usable prescription is left,
#   PHYSICAL_FIT_CHECK when the frame has unverified attributes.
# FITS IN: Q6 advisory answer.
# ======================================================================

"""The recommended next step for staff: an eye test when no prescription is usable, a fit check
when the frame has unverified attributes."""

from collections.abc import Sequence

from customer360.domain.contract.query_result import Claim
from customer360.domain.vocabulary import NextStep, Predicate, RxStatus
from customer360.retrieval.claims import ClaimDraft


def derive_next_step_claims(
    customer_id: str, profile_claims: Sequence[Claim], try_on_drafts: Sequence[ClaimDraft]
) -> tuple[ClaimDraft, ...]:
    statuses = [claim.object for claim in profile_claims if claim.predicate == Predicate.RX_STATUS]
    has_active_profile = RxStatus.ACTIVE.value in statuses
    has_invalid_profile = RxStatus.INVALIDATED.value in statuses
    has_unverified_attribute = any(
        predicate == Predicate.ATTRIBUTE_UNVERIFIED for _subject, predicate, *_ in try_on_drafts
    )
    drafts: list[ClaimDraft] = []
    if has_invalid_profile and not has_active_profile:
        drafts.append(
            (customer_id, Predicate.RECOMMENDED_NEXT_STEP, NextStep.IN_STORE_EYE_TEST.value, ())
        )
    if has_unverified_attribute:
        drafts.append(
            (customer_id, Predicate.RECOMMENDED_NEXT_STEP, NextStep.PHYSICAL_FIT_CHECK.value, ())
        )
    return tuple(drafts)
