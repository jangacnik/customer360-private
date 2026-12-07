# ======================================================================
# STUDY NOTES (local study branch only, not for main)
# ======================================================================
# WHAT: One product from catalog.json. A None field means 'unverified'.
# WHY: Brief 3.3: catalog.json is the only source of product facts. Missing nose-pad or material
#   data is what makes Q6 attributes 'unverified' and Q8 need approval.
# NOTE: extra='ignore' (not 'forbid'): the catalog file has notes fields we do not use.
# ======================================================================

"""Catalog entry: the only source of product facts. None means unverified (brief 7)."""

from pydantic import BaseModel, ConfigDict

from customer360.domain.vocabulary import LensType


class CatalogEntry(BaseModel):
    """Unknown keys, for example notes, are ignored."""

    model_config = ConfigDict(frozen=True, extra="ignore")

    sku: str
    product_family: str | None = None
    variant: str | None = None
    published_material: str | None = None
    weight_g: float | None = None
    nose_pad_spec: str | None = None
    supported_lenses: tuple[LensType, ...] | None = None
