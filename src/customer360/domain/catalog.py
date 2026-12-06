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
