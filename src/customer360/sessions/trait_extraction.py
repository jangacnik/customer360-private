# ======================================================================
# STUDY NOTES (local study branch only, not for main)
# ======================================================================
# WHAT: The distill LLM call and the code that turns its answer into full TraitRecords.
# WHY: Brief 5.2 / 6.3: provenance on every trait, set by code. Never promote an agent suggestion
#   to a requirement.
# HOW: ONE LLM call reads the whole session (one JSON line per turn) and proposes (trait_key,
#   turn_ref, value). Code checks the turn exists, takes the speaker from the stored turn, sets
#   source_type, category, status, IDs and times. Turns with no trait go to discarded_turns.
# FITS IN: sessions/distillation.py.
# ======================================================================

"""Own trait extraction (brief 6.3): the LLM reads the turns, code decides the provenance.

The LLM names the trait, the turn and the value. Code sets the speaker and the source type from
the turn, and the status and category from the vocabulary of brief 5.6. An agent turn always gives
a suggestion. A trait that names a turn that does not exist is dropped.
"""

import hashlib
import json
import unicodedata
from collections.abc import Mapping, Sequence
from typing import assert_never

from pydantic import JsonValue

from customer360.adapters.clock import Clock
from customer360.adapters.llm import LlmError, LlmRequest, StructuredLlmClient
from customer360.domain.contract.traits import DiscardedTurn, DistillResult, TraitRecord
from customer360.domain.result import Err, Ok, Result
from customer360.domain.session import SessionTurn
from customer360.domain.span import TraceId
from customer360.domain.trait_extraction import ExtractedTrait, ExtractedTraits, ExtractedValueField
from customer360.domain.vocabulary import (
    DiscardReason,
    LlmPurpose,
    SourceType,
    Speaker,
    TraitCategory,
    TraitKey,
    TraitStatus,
    trait_category_and_status,
)

TRAIT_ID_LENGTH = 16
KNOWN_TRAIT_KEYS = ", ".join(key.value for key in TraitKey)
# NOTE: The prompt lists the six allowed keys; the schema enum enforces them anyway.
EXTRACTION_INSTRUCTIONS = (
    "Read the session turns. Each line is a JSON object with a turn reference, the speaker and "
    "the text. Write one trait for each durable fact about the customer's eyes, health, frames "
    "or daily life, and for each idea that the agent suggests. Small talk gives no trait. "
    f"Use only these trait keys: {KNOWN_TRAIT_KEYS}. "
    "If no key fits a fact, write no trait for it. A fact gives one trait only. "
    "Give the turn reference of the turn where the fact is said. "
    "Put a list in the items of a value field, and write each item in lower case. "
    f"The value of {TraitKey.FRAME_PREFERENCE.value} has the fields material, weight and bridge. "
    "Each bridge type is one item of the field bridge."
)


# NOTE: Same customer + key + turn -> same ID, so re-distilling updates nodes instead of adding
#   duplicates.
def make_trait_id(customer_id: str, trait_key: str, source_ref: str) -> str:
    """The same customer, key and turn always give the same ID."""
    digest = hashlib.sha256(f"{customer_id}|{trait_key}|{source_ref}".encode()).hexdigest()
    return f"TRAIT-{digest[:TRAIT_ID_LENGTH]}"


# NOTE: json.dumps escapes newlines, so text inside one turn cannot pretend to be a new turn (small
#   injection defence).
def render_turns(turns: Sequence[SessionTurn]) -> str:
    """One JSON object per line. A newline in a text is escaped, so a turn cannot fake another."""
    return "\n".join(
        json.dumps(
            {"turn_ref": turn.turn_ref, "speaker": turn.speaker.value, "text": turn.text},
            ensure_ascii=False,
        )
        for turn in turns
    )


def choose_source_type(speaker: Speaker) -> SourceType:
    """Only a customer turn is a customer report. A turn of a session is never system verified."""
    match speaker:
        case Speaker.CUSTOMER:
            return SourceType.USER_REPORTED
        # NOTE: Anything not said by the customer counts as agent_suggested.
        # ISSUE: A staff or system turn is mapped to agent_suggested, never system_verified. Safe
        #   (tighten-only), but a staff-confirmed fact in a chat can never clear a rule.
        case Speaker.AGENT | Speaker.STAFF | Speaker.SYSTEM:
            return SourceType.AGENT_SUGGESTED
        case _:
            assert_never(speaker)


# NOTE: This is where 'an agent suggestion is always a suggestion' is enforced, in code.
def choose_category_and_status(
    trait_key: TraitKey, source_type: SourceType
) -> tuple[TraitCategory, TraitStatus]:
    """The vocabulary decides. An agent suggestion is always a suggestion. Nobody else suggests."""
    category, status = trait_category_and_status(trait_key)
    match source_type:
        case SourceType.AGENT_SUGGESTED:
            return category, TraitStatus.SUGGESTION
        case SourceType.USER_REPORTED | SourceType.SYSTEM_VERIFIED:
            return category, status if status != TraitStatus.SUGGESTION else TraitStatus.PREFERENCE
        case _:
            assert_never(source_type)


def remove_hidden_characters(text: str) -> str:
    """The live model sometimes writes zero-width characters inside a word. They are noise."""
    return "".join(character for character in text if unicodedata.category(character) != "Cf")


def build_value(fields: Sequence[ExtractedValueField]) -> Mapping[str, JsonValue]:
    value: dict[str, JsonValue] = {}
    for field in fields:
        if field.items:
            value[field.name] = [
                remove_hidden_characters(item).strip().lower() for item in field.items
            ]
        elif field.text is not None:
            value[field.name] = remove_hidden_characters(field.text)
    return value


class TraitExtractor:
    def __init__(self, *, client: StructuredLlmClient, clock: Clock) -> None:
        self._client = client
        self._clock = clock

    async def extract(
        self,
        customer_id: str,
        session_turns: Sequence[SessionTurn],
        trace_id: TraceId,
    ) -> Result[DistillResult, LlmError]:
        request = LlmRequest(
            purpose=LlmPurpose.DISTILL,
            instructions=EXTRACTION_INSTRUCTIONS,
            untrusted_data=render_turns(session_turns),
            customer_id=customer_id,
            trace_id=trace_id,
        )
        match await self._client.parse(request, ExtractedTraits):
            case Err(error=error):
                return Err(error=error)
            case Ok(value=reply):
                return Ok(value=self._build_result(customer_id, session_turns, reply.value.traits))

    def _build_result(
        self,
        customer_id: str,
        session_turns: Sequence[SessionTurn],
        extracted_traits: Sequence[ExtractedTrait],
    ) -> DistillResult:
        turn_by_ref = {turn.turn_ref: turn for turn in session_turns}
        recorded_at = self._clock.now()
        traits: dict[str, TraitRecord] = {}
        for extracted in extracted_traits:
            turn = turn_by_ref.get(extracted.turn_ref)
            # NOTE: A trait that points to a turn that does not exist (LLM invention) is dropped.
            # IMPROVE: it is dropped silently. Count it in the span so a hallucinated turn_ref is
            #   visible.
            if turn is None:
                continue
            source_type = choose_source_type(turn.speaker)
            category, status = choose_category_and_status(extracted.trait_key, source_type)
            trait_id = make_trait_id(customer_id, extracted.trait_key.value, turn.turn_ref)
            traits.setdefault(
                trait_id,
                TraitRecord(
                    trait_id=trait_id,
                    customer_id=customer_id,
                    trait_key=extracted.trait_key.value,
                    category=category,
                    status=status,
                    value=build_value(extracted.value),
                    source_type=source_type,
                    speaker=turn.speaker,
                    source_ref=turn.turn_ref,
                    observed_at=turn.observed_at,
                    recorded_at=recorded_at,
                ),
            )
        source_refs = {trait.source_ref for trait in traits.values()}
        # NOTE: Every turn appears either as a trait source or in discarded_turns (brief 5.2).
        # ISSUE: The reason is always NO_DURABLE_TRAIT, also when the LLM simply missed a fact in
        #   that turn.
        discarded = tuple(
            DiscardedTurn(turn_ref=turn.turn_ref, reason=DiscardReason.NO_DURABLE_TRAIT)
            for turn in session_turns
            if turn.turn_ref not in source_refs
        )
        ordered_traits = tuple(
            sorted(traits.values(), key=lambda trait: (trait.source_ref, trait.trait_key))
        )
        return DistillResult(traits=ordered_traits, discarded_turns=discarded)
