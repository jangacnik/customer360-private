"""Prescription status, try-on claims and next steps (DESIGN 3, brief 5.5, Q6)."""

import json
from datetime import date
from pathlib import Path

from customer360.domain.catalog import CatalogEntry
from customer360.domain.contract.query_result import Claim
from customer360.domain.contract.traits import TraitRecord
from customer360.domain.session import SessionTurn
from customer360.domain.vocabulary import Predicate, SourceType, TraitKey
from customer360.ingestion.event_mapping import IngestedRecord
from customer360.retrieval.claims import make_claim
from customer360.retrieval.next_step import derive_next_step_claims
from customer360.retrieval.product_matching import (
    derive_try_on_claims,
    match_sku_against_traits,
)
from customer360.retrieval.rx_status import derive_profile_claims, find_lasik_date
from customer360.retrieval.snapshot import CustomerSnapshot
from customer360.retrieval.trait_records import read_traits
from support_expectations import claim_patterns, forbidden_claims, missing_claims
from support_graph import (
    ALL_RECORDS,
    CATALOG,
    CUSTOMER_ID,
    EVENTS,
    FACTS_BY_RECORD_ID,
    STEP_ONE,
    build_graph,
    ingest,
    snapshot_of,
)
from support_traits import good_traits

SESSIONS = json.loads(Path("data/sessions.json").read_text(encoding="utf-8"))
LIVE_SESSION_ID = "SESSION-GINZA-LIVE-99"
TRAITS = good_traits()
LIVE_TURNS = tuple(
    SessionTurn.model_validate(
        {
            "turn_ref": raw["turn_ref"],
            "ts": raw["ts"],
            "speaker": raw["speaker"],
            "text": raw["text"],
            "catalog_records": [
                CATALOG[attachment["sku"]].model_dump() for attachment in raw.get("attachments", [])
            ],
        }
    )
    for raw in SESSIONS[LIVE_SESSION_ID]["turns"]
)


def snapshot_with(
    records: list[IngestedRecord], traits: tuple[TraitRecord, ...] = TRAITS
) -> CustomerSnapshot:
    return snapshot_of(build_graph(records, None, traits))


def status_of(claims: tuple[Claim, ...], profile_id: str) -> str:
    [claim] = [
        claim
        for claim in claims
        if claim.subject == profile_id and claim.predicate == Predicate.RX_STATUS
    ]
    return str(claim.object)


def all_claims_for_q6() -> tuple[Claim, ...]:
    snapshot = snapshot_with(STEP_ONE)
    profile_claims = derive_profile_claims(snapshot, read_traits(snapshot))
    try_on = derive_try_on_claims(LIVE_SESSION_ID, LIVE_TURNS, read_traits(snapshot))
    next_step = derive_next_step_claims(CUSTOMER_ID, profile_claims, try_on)
    return (*profile_claims, *(make_claim(draft) for draft in [*try_on, *next_step]))


def test_the_claims_hold_what_q6_requires() -> None:
    """Q6: the frame on the customer, what fits, what is unverified, both 2024 Rx invalidated."""
    must_include, must_not_include = claim_patterns("Q6")
    claims = all_claims_for_q6()
    assert missing_claims(claims, must_include) == []
    assert forbidden_claims(claims, must_not_include) == []


def test_the_traits_are_read_back_from_the_snapshot_with_their_provenance() -> None:
    """Q5: the traits of the graph come back as TraitRecords."""
    read = read_traits(snapshot_with(STEP_ONE))
    assert {trait.trait_key for trait in read} == {key.value for key in TraitKey}
    assert [(trait.trait_id, trait.source_ref) for trait in read] == [
        (trait.trait_id, trait.source_ref)
        for trait in sorted(TRAITS, key=lambda trait: (trait.source_ref, trait.trait_key))
    ]
    frame = next(trait for trait in read if trait.trait_key == "frame_preference")
    assert frame.value["bridge"] == ["keyhole", "saddle"]
    assert frame.source_type == SourceType.USER_REPORTED


def test_a_post_lasik_trait_of_the_customer_invalidates_the_older_profiles() -> None:
    """DESIGN 3: INVALIDATED takes precedence over SUPERSEDED."""
    snapshot = snapshot_with(STEP_ONE)
    claims = derive_profile_claims(snapshot, read_traits(snapshot))
    assert status_of(claims, "RX-2024-01") == "INVALIDATED"
    assert status_of(claims, "RX-2024-02") == "INVALIDATED"


def test_the_new_profile_after_the_surgery_is_active() -> None:
    """Q10: RX-2026-01 was issued after the LASIK date, so it is the profile in use."""
    snapshot = snapshot_with(ALL_RECORDS)
    claims = derive_profile_claims(snapshot, read_traits(snapshot))
    assert status_of(claims, "RX-2026-01") == "ACTIVE"
    assert status_of(claims, "RX-2024-02") == "INVALIDATED"
    assert find_lasik_date(snapshot, read_traits(snapshot)) == date(2026, 1, 22)


def test_without_a_trait_nothing_is_invalidated() -> None:
    """A profile is invalidated by a reported surgery, never by itself."""
    snapshot = snapshot_with(STEP_ONE, ())
    claims = derive_profile_claims(snapshot, ())
    assert status_of(claims, "RX-2024-01") == "SUPERSEDED"
    assert status_of(claims, "RX-2024-02") == "ACTIVE"


def test_a_suggestion_of_an_agent_never_invalidates_a_profile() -> None:
    """Brief 6.3: only a user_reported fact can invalidate a prescription."""
    suggested = tuple(
        trait.model_copy(update={"source_type": SourceType.AGENT_SUGGESTED}) for trait in TRAITS
    )
    snapshot = snapshot_with(STEP_ONE, suggested)
    claims = derive_profile_claims(snapshot, read_traits(snapshot))
    assert status_of(claims, "RX-2024-01") == "SUPERSEDED"


def test_the_lasik_date_falls_back_to_the_date_of_the_reporting_turn() -> None:
    """DESIGN 3: if no ticket names the date, the date of the turn is used."""
    facts_without_date = {**FACTS_BY_RECORD_ID}
    facts_without_date.pop("TCK-1309")
    snapshot = snapshot_with(ingest(EVENTS["step_1"][:21], facts_without_date))
    assert find_lasik_date(snapshot, read_traits(snapshot)) == date(2026, 11, 18)


def test_a_light_frame_matches_a_light_preference_and_the_unknown_stays_unverified() -> None:
    """Brief 7: the weight is in the catalog; the Ultem, bridge and nose-pad facts are not."""
    match = match_sku_against_traits(CATALOG["AU2090T-1A"], TRAITS)
    assert {kind.value for kind in match.matches} == {"lightweight", "resin"}
    assert {attribute.value for attribute in match.unverified} == {
        "ultem_material",
        "bridge_type",
        "nose_pad_material",
    }


def test_a_heavy_or_unweighed_frame_does_not_match_a_light_preference() -> None:
    """A missing weight is unverified, never a guess."""
    heavy = CatalogEntry(sku="HEAVY-1", weight_g=24.0, published_material="Metal")
    unweighed = CatalogEntry(sku="UNKNOWN-1")
    assert match_sku_against_traits(heavy, TRAITS).matches == ()
    assert match_sku_against_traits(unweighed, TRAITS).matches == ()


def test_a_suggestion_of_an_agent_does_not_make_an_attribute_unverified() -> None:
    """Only what the customer reported takes part in the match."""
    suggested = tuple(
        trait.model_copy(update={"source_type": SourceType.AGENT_SUGGESTED}) for trait in TRAITS
    )
    assert match_sku_against_traits(CATALOG["AU2090T-1A"], suggested).unverified == ()


def test_the_try_on_claims_name_the_session_the_frame_and_the_turn() -> None:
    """Q6: SESSION-GINZA-LIVE-99 trying_on AU2090T-1A, from the attachment of turn 1."""
    drafts = derive_try_on_claims(LIVE_SESSION_ID, LIVE_TURNS, TRAITS)
    trying_on = [draft for draft in drafts if draft[1] == Predicate.TRYING_ON]
    assert trying_on == [
        (LIVE_SESSION_ID, Predicate.TRYING_ON, "AU2090T-1A", ("SESSION-GINZA-LIVE-99#1",))
    ]


def test_no_step_is_recommended_when_a_profile_is_active_and_nothing_is_unverified() -> None:
    """The next step follows the claims: nothing invalid and nothing unverified gives nothing."""
    snapshot = snapshot_with(ALL_RECORDS)
    profile_claims = derive_profile_claims(snapshot, read_traits(snapshot))
    assert derive_next_step_claims(CUSTOMER_ID, profile_claims, ()) == ()


def test_a_preference_value_given_as_a_list_is_read_like_a_text() -> None:
    """The live model may put the material or the weight in a list: the match must still work."""
    frame = next(trait for trait in TRAITS if trait.trait_key == "frame_preference")
    as_lists = frame.model_copy(
        update={
            "value": {
                "material": ["Ultem resin"],
                "weight": ["featherweight"],
                "bridge": ["keyhole"],
            }
        }
    )
    match = match_sku_against_traits(CATALOG["AU2090T-1A"], (as_lists,))
    assert {kind.value for kind in match.matches} == {"lightweight", "resin"}
    assert "ultem_material" in {attribute.value for attribute in match.unverified}


def test_a_word_that_the_model_broke_with_a_space_still_matches() -> None:
    """The live model sometimes writes 'ul tem resin'. The keywords are compared without spaces."""
    frame = next(trait for trait in TRAITS if trait.trait_key == "frame_preference")
    for broken_material in ("ul tem resin", f"ul{chr(0x200B)}tem resin", "ULTEM Resin"):
        broken = frame.model_copy(update={"value": {**frame.value, "material": broken_material}})
        match = match_sku_against_traits(CATALOG["AU2090T-1A"], (broken,))
        assert "ultem_material" in {attribute.value for attribute in match.unverified}
        assert "resin" in {kind.value for kind in match.matches}
