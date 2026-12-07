# ======================================================================
# STUDY NOTES (local study branch only, not for main)
# ======================================================================
# WHAT: Reads CustomerTrait nodes from the snapshot back into TraitRecords (traits_referenced in
#   the result).
# FITS IN: query_service.query360; guard rules also use these traits.
# ======================================================================

"""The distilled traits of a snapshot, read back as TraitRecords with their provenance."""

import json

from pydantic import JsonValue

from customer360.domain.contract.traits import TraitRecord
from customer360.domain.vocabulary import (
    NodeType,
    SourceType,
    Speaker,
    TraitCategory,
    TraitStatus,
)
from customer360.retrieval.snapshot import CustomerSnapshot, NodeView


def read_trait(snapshot: CustomerSnapshot, trait: NodeView) -> TraitRecord:
    value: dict[str, JsonValue] = json.loads(trait.text("value_json") or "{}")
    observed_at = trait.moment("observed_at")
    recorded_at = trait.moment("recorded_at")
    if observed_at is None or recorded_at is None:
        message = f"trait {trait.business_id} has no times"
        raise AssertionError(message)
    return TraitRecord(
        trait_id=trait.business_id,
        customer_id=snapshot.customer_id,
        trait_key=str(trait.text("trait_key")),
        category=TraitCategory(trait.text("category")),
        status=TraitStatus(trait.text("status")),
        value=value,
        source_type=SourceType(trait.text("source_type")),
        speaker=Speaker(trait.text("speaker")),
        source_ref=str(trait.text("source_ref")),
        observed_at=observed_at,
        recorded_at=recorded_at,
    )


def read_traits(snapshot: CustomerSnapshot) -> tuple[TraitRecord, ...]:
    traits = [
        read_trait(snapshot, node) for node in snapshot.nodes_of_type(NodeType.CUSTOMER_TRAIT)
    ]
    return tuple(sorted(traits, key=lambda trait: (trait.source_ref, trait.trait_key)))
