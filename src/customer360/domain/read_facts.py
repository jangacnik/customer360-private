"""Facts that the event reader (LLM) extracts from record text. Code decides what they set."""

from typing import Annotated

from pydantic import StringConstraints

from customer360.domain.contract.base import ContractModel
from customer360.domain.time_reference import TimeReference
from customer360.domain.vocabulary import FulfilmentState, SubscriptionStatus

type LanguageCode = Annotated[str, StringConstraints(pattern=r"^[a-z]{2}$")]


class ReadFacts(ContractModel):
    """Every field is optional: null or false means that the text does not say it."""

    fulfilment_state: FulfilmentState | None = None
    subscription_status: SubscriptionStatus | None = None
    amount_jpy: int | None = None
    pd_mm: float | None = None
    return_approved: bool = False
    cancellation_requested: bool = False
    language: LanguageCode | None = None
    lasik_reference: TimeReference | None = None
    referenced_time: TimeReference | None = None
    referenced_store: str | None = None
    refers_to_replacement: bool = False
    product_words: tuple[str, ...] = ()
