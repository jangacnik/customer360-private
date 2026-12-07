# ======================================================================
# STUDY NOTES (local study branch only, not for main)
# ======================================================================
# WHAT: datapoints/ holds our Cognee DataPoint subclasses (typed nodes) and the edge allowlist. No
#   I/O.
# ======================================================================

"""Cognee DataPoint types: the typed graph schema."""

from customer360.datapoints.entities import Order
from customer360.datapoints.events import RefundEvent

# RefundEvent and Order point at each other, so RefundEvent resolves its "Order" type here.
RefundEvent.model_rebuild(_types_namespace={"Order": Order})
