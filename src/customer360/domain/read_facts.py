# ======================================================================
# STUDY NOTES (local study branch only, not for main)
# ======================================================================
# WHAT: The schema of the event reader LLM's output: typed facts read from a record's free text.
# WHY: Some facts exist only in text (fulfilment, PD, language, 'last March'). The LLM fills these
#   typed fields; event_mapping.py decides which fields may set a state.
# FITS IN: ingestion/event_reading.py fills it; ingestion/event_mapping.py and entity_resolution.py
#   use it.
# ======================================================================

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
    # NOTE: A chat may set RETURN_APPROVED, never RETURN_RECEIVED. Received needs a system record
    #   (CLAUDE.md domain rules).
    return_approved: bool = False
    cancellation_requested: bool = False
    language: LanguageCode | None = None
    lasik_reference: TimeReference | None = None
    # NOTE: 'last March' comes back as an offset. Code resolves it against the event date (brief
    #   3.2), never the wall clock.
    referenced_time: TimeReference | None = None
    referenced_store: str | None = None
    refers_to_replacement: bool = False
    # NOTE: Used by entity_resolution.py to score candidate orders for tickets with no order ID
    #   (TCK-902, RTN-101).
    product_words: tuple[str, ...] = ()
