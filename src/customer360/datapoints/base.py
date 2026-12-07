# ======================================================================
# STUDY NOTES (local study branch only, not for main)
# ======================================================================
# WHAT: Base for every node we store: business_id, customer_id, observed_at, recorded_at
#   (bitemporal).
# WHY: identity_fields=['business_id'] gives a stable Cognee ID per business ID, so a re-ingest
#   updates instead of duplicating (INV-1).
# ======================================================================

"""Base DataPoint: business ID identity, customer scope, observed and recorded times.

Cognee reads an edge from a field of type `list[tuple[Edge, Target]]`. The edge fields of our
nodes use `list`, not `tuple`, because Cognee does not accept a tuple of edges.
"""

from datetime import datetime

from cognee.infrastructure.engine import DataPoint
from cognee.infrastructure.engine.models.DataPoint import MetaData
from pydantic import ConfigDict


class CustomerScopedDataPoint(DataPoint):
    model_config = ConfigDict(arbitrary_types_allowed=True, frozen=True)

    business_id: str
    customer_id: str
    observed_at: datetime
    recorded_at: datetime
    # NOTE: index_fields=[] means no vector embedding of our nodes: retrieval is graph traversal
    #   only, no semantic search.
    metadata: MetaData = {"identity_fields": ["business_id"], "index_fields": []}  # noqa: RUF012  # ruff does not know that a Cognee DataPoint is a Pydantic model
