# ======================================================================
# STUDY NOTES (local study branch only, not for main)
# ======================================================================
# WHAT: Typed nodes: Customer, Order, Ticket, ServiceVisit, OpticalProfile, Subscription,
#   Membership, RetailStore, ProductSku, FamilyMember.
# WHY: Brief 6.1: typed nodes, never generic Entity. Edges are fields (Cognee turns DataPoint
#   fields into edges).
# ======================================================================

"""Entity DataPoints: customer, family, stores, SKUs, orders, tickets, visits, plans, Rx."""

# Field(default_factory=list) has no element type for pyright.
# pyright: reportUnknownVariableType=false

from __future__ import annotations

from datetime import date

from cognee.infrastructure.engine import Edge
from pydantic import Field

from customer360.datapoints.base import CustomerScopedDataPoint
from customer360.datapoints.events import RefundEvent, SubscriptionStatusEvent
from customer360.datapoints.trait import CustomerTrait
from customer360.domain.vocabulary import FulfilmentState, LensType


class RetailStore(CustomerScopedDataPoint):
    pass


class ProductSku(CustomerScopedDataPoint):
    """Catalog facts. None means unverified (brief 7)."""

    product_family: str | None = None
    variant: str | None = None
    published_material: str | None = None
    weight_g: float | None = None
    nose_pad_spec: str | None = None
    supported_lenses: tuple[LensType, ...] | None = None


class FamilyMember(CustomerScopedDataPoint):
    name: str | None = None
    relation: str | None = None


class Ticket(CustomerScopedDataPoint):
    language: str | None = None
    return_approved: bool = False
    cancellation_requested: bool = False
    lasik_planned_on: date | None = None
    resolved_by: list[tuple[Edge, Order]] = Field(default_factory=list)


class Order(CustomerScopedDataPoint):
    channel: str | None = None
    description: str | None = None
    amount_jpy: int | None = None
    fulfilment_state: FulfilmentState | None = None
    benefit_type: str | None = None
    purchased_at: list[tuple[Edge, RetailStore]] = Field(default_factory=list)
    reported_in: list[tuple[Edge, Ticket]] = Field(default_factory=list)
    replaced_by: list[tuple[Edge, Order]] = Field(default_factory=list)
    return_initiated: list[tuple[Edge, Ticket]] = Field(default_factory=list)
    refunded_by: list[tuple[Edge, RefundEvent]] = Field(default_factory=list)
    redeemed_under: list[tuple[Edge, Membership]] = Field(default_factory=list)
    beneficiary: list[tuple[Edge, FamilyMember]] = Field(default_factory=list)
    uses_profile: list[tuple[Edge, OpticalProfile]] = Field(default_factory=list)


class Membership(CustomerScopedDataPoint):
    started_by: list[tuple[Edge, Order]] = Field(default_factory=list)


class Subscription(CustomerScopedDataPoint):
    reported_in: list[tuple[Edge, Ticket]] = Field(default_factory=list)
    started_by: list[tuple[Edge, Order]] = Field(default_factory=list)
    cancelled_by: list[tuple[Edge, SubscriptionStatusEvent]] = Field(default_factory=list)
    cancellation_requested_in: list[tuple[Edge, Ticket]] = Field(default_factory=list)


class ServiceVisit(CustomerScopedDataPoint):
    serviced_at: list[tuple[Edge, RetailStore]] = Field(default_factory=list)
    services: list[tuple[Edge, Order]] = Field(default_factory=list)
    fit_checked: list[tuple[Edge, ProductSku]] = Field(default_factory=list)


class OpticalProfile(CustomerScopedDataPoint):
    pd_mm: float | None = None
    superseded_by: list[tuple[Edge, OpticalProfile]] = Field(default_factory=list)
    verified_by: list[tuple[Edge, ServiceVisit]] = Field(default_factory=list)


class Customer(CustomerScopedDataPoint):
    name: str
    city: str
    occupation: str
    phone_token: str
    email_token: str
    placed: list[tuple[Edge, Order]] = Field(default_factory=list)
    has_trait: list[tuple[Edge, CustomerTrait]] = Field(default_factory=list)
