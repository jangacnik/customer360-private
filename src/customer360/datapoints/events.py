# ======================================================================
# STUDY NOTES (local study branch only, not for main)
# ======================================================================
# WHAT: Append-only event nodes (RefundEvent, SubscriptionStatusEvent).
# WHY: Brief 6.2: a state change is a new event node + edge; current state is computed at read
#   time.
# ======================================================================

"""LifecycleEvent DataPoints for state changes: RefundEvent, SubscriptionStatusEvent."""

# Field(default_factory=list) has no element type for pyright.
# pyright: reportUnknownVariableType=false

from __future__ import annotations

from typing import TYPE_CHECKING

from cognee.infrastructure.engine import Edge
from pydantic import Field

from customer360.datapoints.base import CustomerScopedDataPoint
from customer360.domain.vocabulary import SubscriptionStatus

if TYPE_CHECKING:
    from customer360.datapoints.entities import Order


class LifecycleEvent(CustomerScopedDataPoint):
    pass


class RefundEvent(LifecycleEvent):
    amount_jpy: int | None = None
    refund_charged_against: list[tuple[Edge, Order]] = Field(default_factory=list)


class SubscriptionStatusEvent(LifecycleEvent):
    new_status: SubscriptionStatus | None = None
