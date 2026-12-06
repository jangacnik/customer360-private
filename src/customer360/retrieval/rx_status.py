"""Prescription status (DESIGN section 3): ACTIVE, SUPERSEDED or INVALIDATED.

A user-reported post-LASIK trait invalidates every profile that was issued before the LASIK date.
A suggestion of an agent never does. INVALIDATED takes precedence over SUPERSEDED.
"""

from collections.abc import Sequence
from datetime import date

from customer360.domain.contract.query_result import Claim
from customer360.domain.contract.traits import TraitRecord
from customer360.domain.vocabulary import (
    EdgeRelation,
    NodeType,
    Predicate,
    RxStatus,
    SourceType,
    TraitKey,
)
from customer360.retrieval.claims import ClaimDraft, make_claim
from customer360.retrieval.snapshot import CustomerSnapshot, NodeView


def find_lasik_date(snapshot: CustomerSnapshot, traits: Sequence[TraitRecord]) -> date | None:
    """The LASIK date of the ticket that names it, else the date of the turn that reported it."""
    reported = [
        trait
        for trait in traits
        if trait.trait_key == TraitKey.POST_LASIK_DISTANCE_PLANO.value
        and trait.source_type == SourceType.USER_REPORTED
    ]
    if not reported:
        return None
    ticket_dates = [
        planned
        for ticket in snapshot.nodes_of_type(NodeType.TICKET)
        if (planned := ticket.day("lasik_planned_on")) is not None
    ]
    if ticket_dates:
        return min(ticket_dates)
    return min(trait.observed_at.date() for trait in reported)


def choose_rx_status(
    snapshot: CustomerSnapshot, profile: NodeView, lasik_date: date | None
) -> RxStatus:
    issued_on = profile.moment("observed_at")
    if lasik_date is not None and issued_on is not None and issued_on.date() < lasik_date:
        return RxStatus.INVALIDATED
    if snapshot.outgoing(profile.business_id, EdgeRelation.SUPERSEDED_BY):
        return RxStatus.SUPERSEDED
    return RxStatus.ACTIVE


def derive_profile_claims(
    snapshot: CustomerSnapshot, traits: Sequence[TraitRecord]
) -> tuple[Claim, ...]:
    lasik_date = find_lasik_date(snapshot, traits)
    drafts: list[ClaimDraft] = []
    for profile in snapshot.nodes_of_type(NodeType.OPTICAL_PROFILE):
        profile_id = profile.business_id
        status = choose_rx_status(snapshot, profile, lasik_date)
        drafts.append((profile_id, Predicate.RX_STATUS, status.value, (profile_id,)))
        pd_mm = profile.number("pd_mm")
        if pd_mm is not None:
            drafts.append((profile_id, Predicate.PD_MM, pd_mm, (profile_id,)))
        drafts.extend(
            (profile_id, Predicate.SUPERSEDED_BY, newer.business_id, (profile_id,))
            for newer in snapshot.outgoing(profile_id, EdgeRelation.SUPERSEDED_BY)
        )
        drafts.extend(
            (profile_id, Predicate.VERIFIED_BY, visit.business_id, (profile_id, visit.business_id))
            for visit in snapshot.outgoing(profile_id, EdgeRelation.VERIFIED_BY)
        )
    return tuple(make_claim(draft) for draft in sorted(set(drafts), key=str))
