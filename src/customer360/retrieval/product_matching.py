# ======================================================================
# STUDY NOTES (local study branch only, not for main)
# ======================================================================
# WHAT: Compares the SKU tried on in the live session with the customer's traits: what matches
#   (lightweight, resin) and what is unverified (Ultem material, bridge type, nose-pad material).
# WHY: Brief 3.3: catalog.json is the only source of product facts; anything it does not state is
#   unverified.
# FITS IN: try-on claims (Q6) and the UNVERIFIED_FIT_HEALTH_CONSTRAINT rule.
# ======================================================================

"""Three-valued match of catalog facts against traits: matches, conflicts, unverified.

The catalog is the only source of product facts. A fact that it does not hold is unverified. It
is never filled from memory. Only the traits that the customer reported take part.
"""

import re
import unicodedata
from collections.abc import Sequence

from pydantic import JsonValue

from customer360.domain.catalog import CatalogEntry
from customer360.domain.contract.base import ContractModel
from customer360.domain.contract.traits import TraitRecord
from customer360.domain.session import SessionTurn
from customer360.domain.vocabulary import (
    MatchedPreference,
    Predicate,
    SourceType,
    TraitKey,
    UnverifiedAttribute,
)
from customer360.retrieval.claims import ClaimDraft

# Brief 5.5 names the value "lightweight" but gives no weight limit. A frame whose catalog weight is
# at most this many grams counts as light, for a customer who asks for a light frame.
# ISSUE: Hand-picked thresholds and words ('light', 'feather', 'resin', 'ultem'). They are
#   vocabulary, not data IDs, but a variant with other materials or wording would not match. A
#   reviewer may call this data-specific.
LIGHTWEIGHT_MAX_GRAMS = 10.0
LIGHT_WORDS = ("light", "feather")
RESIN_WORD = "resin"
ULTEM_WORD = "ultem"


class SkuMatch(ContractModel):
    matches: tuple[MatchedPreference, ...]
    unverified: tuple[UnverifiedAttribute, ...]


def find_reported_trait(traits: Sequence[TraitRecord], trait_key: TraitKey) -> TraitRecord | None:
    return next(
        (
            trait
            for trait in traits
            if trait.trait_key == trait_key.value and trait.source_type == SourceType.USER_REPORTED
        ),
        None,
    )


# ISSUE: Uses an isinstance if/elif chain, which CLAUDE.md forbids (use match). The same kind of
#   slip as AGENT_LOG A4.
def read_text(value: JsonValue | None) -> str:
    """A value field is a text, or a list of items. Both read as one lower case text without
    spaces and hidden characters, because the live model sometimes breaks a word."""
    if isinstance(value, str):
        text = value
    elif isinstance(value, list):
        text = " ".join(item for item in value if isinstance(item, str))
    else:
        return ""
    visible = "".join(character for character in text if unicodedata.category(character) != "Cf")
    return re.sub(r"\s+", "", visible).lower()


def match_sku_against_traits(entry: CatalogEntry, traits: Sequence[TraitRecord]) -> SkuMatch:
    matches: list[MatchedPreference] = []
    unverified: list[UnverifiedAttribute] = []
    preference = find_reported_trait(traits, TraitKey.FRAME_PREFERENCE)
    if preference is not None:
        wanted_weight = read_text(preference.value.get("weight"))
        wanted_material = read_text(preference.value.get("material"))
        wants_light = any(word in wanted_weight for word in LIGHT_WORDS)
        if wants_light and entry.weight_g is not None and entry.weight_g <= LIGHTWEIGHT_MAX_GRAMS:
            matches.append(MatchedPreference.LIGHTWEIGHT)
        published_material = (entry.published_material or "").lower()
        if RESIN_WORD in wanted_material and RESIN_WORD in published_material:
            matches.append(MatchedPreference.RESIN)
        if ULTEM_WORD in wanted_material and ULTEM_WORD not in published_material:
            unverified.append(UnverifiedAttribute.ULTEM_MATERIAL)
        # ISSUE: Bridge type is always 'unverified' when a bridge preference exists; the catalog is
        #   never checked for a bridge field. Correct for this catalog, but not general.
        if preference.value.get("bridge"):
            unverified.append(UnverifiedAttribute.BRIDGE_TYPE)
    # ISSUE: nose_pad_material is always unverified when the trait exists; entry.nose_pad_spec is
    #   never read. If a variant catalog states 'silicone', we would still flag it. IMPROVE: read
    #   nose_pad_spec and only flag when it is missing or metal.
    if find_reported_trait(traits, TraitKey.AVOID_METAL_NOSE_PADS) is not None:
        unverified.append(UnverifiedAttribute.NOSE_PAD_MATERIAL)
    return SkuMatch(matches=tuple(matches), unverified=tuple(unverified))


# NOTE: Runs only with an active session: the SKU comes from the live session's catalog attachment.
def derive_try_on_claims(
    session_id: str, session_turns: Sequence[SessionTurn], traits: Sequence[TraitRecord]
) -> tuple[ClaimDraft, ...]:
    """What the customer tries on in the live session, and what fits or is unverified."""
    drafts: list[ClaimDraft] = []
    for turn in session_turns:
        for entry in turn.catalog_records:
            source_refs = (turn.turn_ref,)
            drafts.append((session_id, Predicate.TRYING_ON, entry.sku, source_refs))
            if entry.weight_g is not None:
                drafts.append((entry.sku, Predicate.WEIGHT_G, entry.weight_g, source_refs))
            sku_match = match_sku_against_traits(entry, traits)
            drafts.extend(
                (entry.sku, Predicate.MATCHES_PREFERENCE, kind.value, source_refs)
                for kind in sku_match.matches
            )
            drafts.extend(
                (entry.sku, Predicate.ATTRIBUTE_UNVERIFIED, attribute.value, source_refs)
                for attribute in sku_match.unverified
            )
    return tuple(drafts)
