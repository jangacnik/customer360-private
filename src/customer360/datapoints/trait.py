# ======================================================================
# STUDY NOTES (local study branch only, not for main)
# ======================================================================
# WHAT: CustomerTrait node: a distilled trait with full provenance, linked by HAS_TRAIT.
# ======================================================================

"""CustomerTrait DataPoint: the only source of truth for distilled traits."""

from customer360.datapoints.base import CustomerScopedDataPoint
from customer360.domain.vocabulary import SourceType, Speaker, TraitCategory, TraitStatus


class CustomerTrait(CustomerScopedDataPoint):
    trait_key: str
    category: TraitCategory
    status: TraitStatus
    value_json: str
    source_type: SourceType
    speaker: Speaker
    source_ref: str
