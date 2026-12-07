# ======================================================================
# STUDY NOTES (local study branch only, not for main)
# ======================================================================
# WHAT: Links a chat that names no order (TCK-902, RTN-101) to the order it concerns, by scoring
#   candidate orders.
# WHY: Brief 7.2: resolve both at ingestion time and record how in the trace.
# HOW: points for date match (3), store match (2), 'replacement' match (2), each product word (1).
#   Resolve only if the best score is >= 3 and strictly higher than the runner-up.
# FITS IN: ingestion_service._resolve_chat.
# ======================================================================

"""Link a chat without an order ID to an order, from its text and date (brief 7.2)."""

import re
from collections.abc import Mapping, Sequence
from datetime import date, timedelta
from typing import assert_never

from customer360.domain.contract.base import ContractModel
from customer360.domain.read_facts import ReadFacts
from customer360.domain.records import (
    ChatTranscriptRecord,
    CustomerProfileRecord,
    OrderRecord,
    RefundEventRecord,
    ServiceLogRecord,
    SourceRecord,
    StorePurchaseRecord,
    SubscriptionStatusEventRecord,
    SystemEventRecord,
)
from customer360.domain.span import SpanAttributeValue
from customer360.domain.time_reference import DateRange, resolve_time_reference

# NOTE: Hand-tuned weights. IMPROVE: they work for the data pack and our variant fixture; a
#   different variant phrasing could tie scores, and then the ticket stays unlinked (safe, but a
#   check fails).
TIME_MATCH_SCORE = 3
STORE_MATCH_SCORE = 2
REPLACEMENT_MATCH_SCORE = 2
PRODUCT_WORD_SCORE = 1
MINIMUM_RESOLVED_SCORE = 3
TIME_TOLERANCE_DAYS = 3
MINIMUM_PREFIX_MATCH_LENGTH = 4
TRACE_CANDIDATE_LIMIT = 5
WORD_PATTERN = re.compile(r"[a-z0-9]+")
STORE_STOP_WORDS = frozenset({"store", "shop", "branch"})


class OrderCandidate(ContractModel):
    order_id: str
    observed_on: date
    store_name: str | None
    description: str
    replaces_order_id: str | None


class ScoredCandidate(ContractModel):
    order_id: str
    score: int


class Resolved(ContractModel):
    order_id: str
    ranking: tuple[ScoredCandidate, ...]


class Unresolved(ContractModel):
    ranking: tuple[ScoredCandidate, ...]


type ResolutionOutcome = Resolved | Unresolved


def candidate_from_record(record: SourceRecord) -> OrderCandidate | None:
    match record:
        case OrderRecord():
            return OrderCandidate(
                order_id=record.id,
                observed_on=record.observed_at.date(),
                store_name=None,
                description=record.details,
                replaces_order_id=None,
            )
        case StorePurchaseRecord():
            return OrderCandidate(
                order_id=record.id,
                observed_on=record.observed_at.date(),
                store_name=record.location,
                description=record.details,
                replaces_order_id=None,
            )
        case SystemEventRecord():
            return OrderCandidate(
                order_id=record.id,
                observed_on=record.observed_at.date(),
                store_name=None,
                description=record.details,
                replaces_order_id=record.replaces_order_id,
            )
        case (
            CustomerProfileRecord()
            | ChatTranscriptRecord()
            | ServiceLogRecord()
            | RefundEventRecord()
            | SubscriptionStatusEventRecord()
        ):
            return None
        case _:
            assert_never(record)


def split_words(text: str) -> frozenset[str]:
    return frozenset(WORD_PATTERN.findall(text.lower()))


def words_match(first_word: str, second_word: str) -> bool:
    """Equal, or one is the start of the other: 'aviators' matches 'aviator'."""
    shorter, longer = sorted((first_word, second_word), key=len)
    return first_word == second_word or (
        len(shorter) >= MINIMUM_PREFIX_MATCH_LENGTH and longer.startswith(shorter)
    )


# NOTE: A replacement order inherits the words of the order it replaced, so 'the replacement
#   Aviators' matches ORD-5002 through ORD-5001's description.
def describe_with_replaced_orders(
    candidate: OrderCandidate, candidates_by_id: Mapping[str, OrderCandidate]
) -> str:
    """A replacement carries the description of the order that it replaces."""
    descriptions = [candidate.description]
    visited = {candidate.order_id}
    replaced_id = candidate.replaces_order_id
    while (
        replaced_id is not None and replaced_id not in visited and replaced_id in candidates_by_id
    ):
        visited.add(replaced_id)
        replaced = candidates_by_id[replaced_id]
        descriptions.append(replaced.description)
        replaced_id = replaced.replaces_order_id
    return " ".join(descriptions)


def is_in_window(day: date, window: DateRange) -> bool:
    tolerance = timedelta(days=TIME_TOLERANCE_DAYS)
    return window.start - tolerance <= day <= window.end + tolerance


def score_candidate(
    candidate: OrderCandidate,
    facts: ReadFacts,
    window: DateRange | None,
    candidates_by_id: Mapping[str, OrderCandidate],
) -> int:
    score = 0
    if window is not None and is_in_window(candidate.observed_on, window):
        score += TIME_MATCH_SCORE
    if facts.referenced_store is not None and candidate.store_name is not None:
        referenced_words = split_words(facts.referenced_store) - STORE_STOP_WORDS
        store_words = split_words(candidate.store_name) - STORE_STOP_WORDS
        if referenced_words & store_words:
            score += STORE_MATCH_SCORE
    if facts.refers_to_replacement and candidate.replaces_order_id is not None:
        score += REPLACEMENT_MATCH_SCORE
    order_words = split_words(describe_with_replaced_orders(candidate, candidates_by_id))
    for product_word in {word.lower() for word in facts.product_words}:
        if any(words_match(product_word, order_word) for order_word in order_words):
            score += PRODUCT_WORD_SCORE
    return score


# NOTE: Only orders on or before the chat date are candidates. A tie means Unresolved: the system
#   never guesses.
def resolve_order_reference(
    chat: ChatTranscriptRecord, facts: ReadFacts, candidates: Sequence[OrderCandidate]
) -> ResolutionOutcome:
    """Score each earlier order. Resolve only when one order clearly wins."""
    chat_date = chat.observed_at.date()
    earlier_candidates = [item for item in candidates if item.observed_on <= chat_date]
    candidates_by_id = {item.order_id: item for item in earlier_candidates}
    window = (
        resolve_time_reference(facts.referenced_time, chat_date)
        if facts.referenced_time is not None
        else None
    )
    ranking = tuple(
        sorted(
            (
                ScoredCandidate(
                    order_id=item.order_id,
                    score=score_candidate(item, facts, window, candidates_by_id),
                )
                for item in earlier_candidates
            ),
            key=lambda scored: (-scored.score, scored.order_id),
        )
    )
    if not ranking:
        return Unresolved(ranking=ranking)
    best = ranking[0]
    runner_up_score = ranking[1].score if len(ranking) > 1 else 0
    if best.score >= MINIMUM_RESOLVED_SCORE and best.score > runner_up_score:
        return Resolved(order_id=best.order_id, ranking=ranking)
    return Unresolved(ranking=ranking)


# NOTE: The trace gets IDs and scores only, never the ticket text (privacy rules).
def describe_resolution(
    record_id: str, outcome: ResolutionOutcome
) -> Mapping[str, SpanAttributeValue]:
    """Span attributes for the ingestion span: IDs and scores, never text."""
    match outcome:
        case Resolved():
            resolved_order_id = outcome.order_id
        case Unresolved():
            resolved_order_id = ""
        case _:
            assert_never(outcome)
    return {
        "method": "scored_candidates",
        "record_id": record_id,
        "resolved_order_id": resolved_order_id,
        "candidates": tuple(
            f"{scored.order_id}:{scored.score}"
            for scored in outcome.ranking[:TRACE_CANDIDATE_LIMIT]
        ),
    }
