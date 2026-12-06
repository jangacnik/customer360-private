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
    metadata: MetaData = {"identity_fields": ["business_id"], "index_fields": []}  # noqa: RUF012  # ruff does not know that a Cognee DataPoint is a Pydantic model
