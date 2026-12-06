"""Lifecycle claims: pure functions over the visited subgraph (brief 5.5, Q1 to Q4)."""

from collections.abc import Mapping

import pytest

from customer360.domain.contract.query_result import Claim
from customer360.domain.vocabulary import Predicate
from customer360.retrieval.claims import derive_lifecycle_claims
from customer360.retrieval.snapshot import CustomerSnapshot, build_snapshot
from support_expectations import claim_patterns, forbidden_claims, missing_claims
from support_graph import CUSTOMER_ID, STEP_ONE, build_graph, snapshot_of

SNAPSHOT = snapshot_of(build_graph(STEP_ONE))


def build_snapshot_of(
    nodes: Mapping[str, Mapping[str, object]], edges: list[tuple[str, str, str]]
) -> CustomerSnapshot:
    return build_snapshot(CUSTOMER_ID, nodes, edges)


CLAIMS = derive_lifecycle_claims(SNAPSHOT)


def find_claims(claims: tuple[Claim, ...], subject: str, predicate: Predicate) -> list[Claim]:
    return [claim for claim in claims if claim.subject == subject and claim.predicate == predicate]


@pytest.mark.parametrize("query_id", ["Q1", "Q2", "Q3", "Q4"])
def test_the_claims_hold_what_the_expected_results_require(query_id: str) -> None:
    """Q1 to Q4: every required claim is derived, and no forbidden claim is."""
    must_include, must_not_include = claim_patterns(query_id)
    assert missing_claims(CLAIMS, must_include) == []
    assert forbidden_claims(CLAIMS, must_not_include) == []


def test_a_return_is_approved_but_never_received_without_a_store_event() -> None:
    """Brief 6.2: RETURN_APPROVED is not RETURN_RECEIVED unless an event confirms the receipt."""
    [state] = find_claims(CLAIMS, "ORD-5002", Predicate.RETURN_STATE)
    [received] = find_claims(CLAIMS, "ORD-5002", Predicate.PHYSICAL_RETURN_CONFIRMED)
    assert (state.object, received.object) == ("RETURN_APPROVED", False)
    assert state.source_refs == ("RTN-101",)


def test_a_return_ticket_that_was_not_approved_gives_none() -> None:
    """The state comes from the return approval that the ticket carries."""
    nodes = {
        "ORD-1": {"business_id": "ORD-1", "type": "Order"},
        "RTN-1": {"business_id": "RTN-1", "type": "Ticket", "return_approved": False},
    }
    snapshot = build_snapshot_of(nodes, [("ORD-1", "RETURN_INITIATED", "RTN-1")])
    [state] = find_claims(derive_lifecycle_claims(snapshot), "ORD-1", Predicate.RETURN_STATE)
    assert state.object == "NONE"


def test_a_subscription_without_a_cancellation_event_is_active() -> None:
    """Brief 5.5: subscription_status is ACTIVE or CANCELLED."""
    nodes = {
        "SUB-1": {"business_id": "SUB-1", "type": "Subscription"},
        "ORD-1": {"business_id": "ORD-1", "type": "Order"},
    }
    snapshot = build_snapshot_of(nodes, [("SUB-1", "STARTED_BY", "ORD-1")])
    [status] = find_claims(
        derive_lifecycle_claims(snapshot), "SUB-1", Predicate.SUBSCRIPTION_STATUS
    )
    assert status.object == "ACTIVE"


def test_a_cancellation_reason_needs_a_request_and_a_planned_procedure() -> None:
    """Code decides the reason: a cancellation request on a ticket that names a LASIK date."""
    [reason] = find_claims(CLAIMS, "SUB-CONTACT-01", Predicate.CANCELLATION_REASON)
    assert reason.object == "PLANNED_LASIK"
    assert reason.source_refs == ("TCK-1309",)


def test_the_benefit_count_counts_redeemed_orders_and_not_enquiries() -> None:
    """Q4: two orders were redeemed under the membership; the enquiry of the wife is not one."""
    [count] = find_claims(CLAIMS, "CARE-PLUS-01", Predicate.BENEFIT_TRANSACTION_COUNT)
    assert count.object == 2
    assert set(count.source_refs) == {"ORD-5007", "ORD-5008"}


def test_claims_only_mention_nodes_of_the_visited_subgraph() -> None:
    """Brief 6.4: a claim never leaks a node that the query did not visit."""
    visited = {"ORD-5001", "ORD-5002", "TCK-771"}
    claims = derive_lifecycle_claims(SNAPSHOT.restrict(visited))
    mentioned = {claim.subject for claim in claims} | {str(claim.object) for claim in claims}
    assert "RFD-882" not in mentioned
    assert all(subject in visited for subject in {claim.subject for claim in claims})
    assert find_claims(claims, "ORD-5001", Predicate.REPLACED_BY)[0].object == "ORD-5002"


def test_every_claim_has_a_source_and_the_claims_have_a_fixed_order() -> None:
    """Assertions run on structured fields, so the claims must be stable (INV-1)."""
    assert all(claim.source_refs for claim in CLAIMS)
    again = derive_lifecycle_claims(snapshot_of(build_graph(STEP_ONE)))
    assert [claim.model_dump() for claim in CLAIMS] == [claim.model_dump() for claim in again]
    assert CUSTOMER_ID not in {claim.subject for claim in CLAIMS if claim.source_refs == ()}
