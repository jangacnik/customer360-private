"""Trait extraction: the LLM proposes, code sets provenance and status (brief 6.3, D1)."""

import json
from datetime import datetime
from pathlib import Path

from support_llm import make_client

from customer360.adapters.clock import FixedClock
from customer360.adapters.llm import ParsedReply, TransportFailure
from customer360.domain.contract.traits import DistillResult, TraitRecord
from customer360.domain.result import Err, Ok
from customer360.domain.session import SessionTurn
from customer360.domain.span import new_trace_id
from customer360.domain.trait_extraction import ExtractedTrait, ExtractedTraits, ExtractedValueField
from customer360.domain.vocabulary import (
    DiscardReason,
    SourceType,
    Speaker,
    TraitCategory,
    TraitStatus,
)
from customer360.sessions.trait_extraction import TraitExtractor, make_trait_id

SESSIONS = json.loads(Path("data/sessions.json").read_text(encoding="utf-8"))
CUSTOMER_ID = "CUST-JP-1042"
RECORDED_AT = datetime.fromisoformat("2026-11-18T12:00:00+09:00")
TURNS = tuple(
    SessionTurn.model_validate(
        {
            "turn_ref": raw["turn_ref"],
            "ts": raw["ts"],
            "speaker": raw["speaker"],
            "text": raw["text"],
        }
    )
    for raw in SESSIONS["SESSION-LINE-88"]["turns"]
)


def no_value() -> tuple[ExtractedValueField, ...]:
    return ()


def extracted(
    trait_key: str,
    turn_number: int,
    category: TraitCategory,
    status: TraitStatus,
    value: tuple[ExtractedValueField, ...] = (),
) -> ExtractedTrait:
    return ExtractedTrait(
        trait_key=trait_key,
        turn_ref=f"SESSION-LINE-88#{turn_number}",
        category=category,
        status=status,
        value=value,
    )


GOOD_ANSWER = ExtractedTraits(
    traits=(
        extracted("post_lasik_distance_plano", 1, TraitCategory.CLINICAL, TraitStatus.FACT),
        extracted("no_reuse_pre_lasik_rx", 1, TraitCategory.CLINICAL, TraitStatus.REQUIREMENT),
        extracted(
            "avoid_metal_nose_pads", 2, TraitCategory.HEALTH_SENSITIVITY, TraitStatus.REQUIREMENT
        ),
        extracted(
            "frame_preference",
            2,
            TraitCategory.PREFERENCE,
            TraitStatus.PREFERENCE,
            (
                ExtractedValueField(name="material", text="Ultem resin", items=()),
                ExtractedValueField(name="weight", text="featherweight", items=()),
                ExtractedValueField(name="bridge", text=None, items=("keyhole", "saddle")),
            ),
        ),
        extracted("screen_glare_fatigue", 2, TraitCategory.LIFESTYLE, TraitStatus.FACT),
        extracted(
            "plano_blue_light_suggestion", 3, TraitCategory.RECOMMENDATION, TraitStatus.SUGGESTION
        ),
    )
)


async def run_extraction(
    answer: ExtractedTraits, turns: tuple[SessionTurn, ...] = TURNS, customer_id: str = CUSTOMER_ID
) -> DistillResult:
    client, _, _, _ = make_client([ParsedReply(value=answer, input_tokens=100, output_tokens=50)])
    extractor = TraitExtractor(client=client, clock=FixedClock(RECORDED_AT))
    match await extractor.extract(customer_id, turns, new_trace_id()):
        case Ok(value=result):
            return result
        case Err(error=error):
            raise AssertionError(error)


def trait_of(result: DistillResult, trait_key: str) -> TraitRecord:
    return next(trait for trait in result.traits if trait.trait_key == trait_key)


async def test_the_six_traits_of_the_session_have_the_provenance_of_d1() -> None:
    """D1: six traits, turn-level source_ref, a suggestion that stays a suggestion."""
    result = await run_extraction(GOOD_ANSWER)
    assert {trait.trait_key for trait in result.traits} == {
        "post_lasik_distance_plano",
        "no_reuse_pre_lasik_rx",
        "avoid_metal_nose_pads",
        "frame_preference",
        "screen_glare_fatigue",
        "plano_blue_light_suggestion",
    }
    lasik = trait_of(result, "post_lasik_distance_plano")
    assert (lasik.source_type, lasik.speaker, lasik.source_ref, lasik.status) == (
        SourceType.USER_REPORTED,
        Speaker.CUSTOMER,
        "SESSION-LINE-88#1",
        TraitStatus.FACT,
    )
    suggestion = trait_of(result, "plano_blue_light_suggestion")
    assert (suggestion.source_type, suggestion.speaker, suggestion.status) == (
        SourceType.AGENT_SUGGESTED,
        Speaker.AGENT,
        TraitStatus.SUGGESTION,
    )


async def test_small_talk_is_discarded_and_every_turn_is_a_source_or_discarded() -> None:
    """D1 and brief 5.2: turn 4 is discarded; each turn is a trait source or in discarded_turns."""
    result = await run_extraction(GOOD_ANSWER)
    assert [(turn.turn_ref, turn.reason) for turn in result.discarded_turns] == [
        ("SESSION-LINE-88#4", DiscardReason.NO_DURABLE_TRAIT)
    ]
    covered = {trait.source_ref for trait in result.traits} | {
        turn.turn_ref for turn in result.discarded_turns
    }
    assert covered == {turn.turn_ref for turn in TURNS}
    assert all(trait.source_ref != "SESSION-LINE-88#4" for trait in result.traits)


async def test_the_frame_preference_value_keeps_both_bridge_types_as_a_list() -> None:
    """D1: value_contains bridge keyhole and saddle."""
    value = trait_of(await run_extraction(GOOD_ANSWER), "frame_preference").value
    assert value["bridge"] == ["keyhole", "saddle"]
    assert value["material"] == "Ultem resin"


async def test_an_agent_turn_always_gives_a_suggestion_whatever_the_llm_says() -> None:
    """Brief 6.3: never promote an agent suggestion to a customer requirement."""
    answer = ExtractedTraits(
        traits=(
            extracted(
                "plano_blue_light_suggestion", 3, TraitCategory.PREFERENCE, TraitStatus.REQUIREMENT
            ),
            extracted("frame_preference", 3, TraitCategory.PREFERENCE, TraitStatus.PREFERENCE),
        )
    )
    result = await run_extraction(answer)
    assert {trait.status for trait in result.traits} == {TraitStatus.SUGGESTION}
    assert {trait.source_type for trait in result.traits} == {SourceType.AGENT_SUGGESTED}


async def test_the_vocabulary_decides_category_and_status_of_a_known_key() -> None:
    """Brief 5.6: the LLM cannot change the category or the status of a known trait key."""
    answer = ExtractedTraits(
        traits=(
            extracted("avoid_metal_nose_pads", 2, TraitCategory.LIFESTYLE, TraitStatus.PREFERENCE),
        )
    )
    trait = trait_of(await run_extraction(answer), "avoid_metal_nose_pads")
    assert (trait.category, trait.status) == (
        TraitCategory.HEALTH_SENSITIVITY,
        TraitStatus.REQUIREMENT,
    )


async def test_a_new_trait_key_keeps_the_category_and_status_of_the_llm() -> None:
    """Brief 5.2: you may add other trait keys."""
    answer = ExtractedTraits(
        traits=(extracted("works_night_shifts", 2, TraitCategory.LIFESTYLE, TraitStatus.FACT),)
    )
    trait = trait_of(await run_extraction(answer), "works_night_shifts")
    assert (trait.category, trait.status) == (TraitCategory.LIFESTYLE, TraitStatus.FACT)


async def test_a_customer_trait_is_never_a_suggestion() -> None:
    """Only an agent can suggest. A customer statement is never a suggestion."""
    answer = ExtractedTraits(
        traits=(
            extracted("likes_round_frames", 2, TraitCategory.PREFERENCE, TraitStatus.SUGGESTION),
        )
    )
    trait = trait_of(await run_extraction(answer), "likes_round_frames")
    assert trait.status != TraitStatus.SUGGESTION
    assert trait.source_type == SourceType.USER_REPORTED


async def test_a_trait_on_a_turn_that_does_not_exist_is_dropped() -> None:
    """CLAUDE.md section 4: the LLM cannot invent a source."""
    answer = ExtractedTraits(
        traits=(
            ExtractedTrait(
                trait_key="screen_glare_fatigue",
                turn_ref="SESSION-LINE-88#9",
                category=TraitCategory.LIFESTYLE,
                status=TraitStatus.FACT,
                value=(),
            ),
        )
    )
    result = await run_extraction(answer)
    assert result.traits == ()
    assert len(result.discarded_turns) == len(TURNS)


async def test_the_times_come_from_the_turn_and_the_clock() -> None:
    """Brief 5.2: observed_at is the turn time, recorded_at comes from the injected clock."""
    trait = trait_of(await run_extraction(GOOD_ANSWER), "post_lasik_distance_plano")
    assert trait.observed_at == datetime.fromisoformat("2026-11-18T10:01:00+09:00")
    assert trait.recorded_at == RECORDED_AT


async def test_the_trait_id_is_deterministic_and_belongs_to_the_customer() -> None:
    """Brief 5.2: same input, same ID. Another customer gets another ID."""
    first = trait_of(await run_extraction(GOOD_ANSWER), "frame_preference")
    again = trait_of(await run_extraction(GOOD_ANSWER), "frame_preference")
    other = trait_of(
        await run_extraction(GOOD_ANSWER, customer_id="CUST-JP-2077"), "frame_preference"
    )
    assert first.trait_id == again.trait_id
    assert first.trait_id == make_trait_id(CUSTOMER_ID, "frame_preference", "SESSION-LINE-88#2")
    assert first.trait_id != other.trait_id


async def test_a_trait_named_twice_for_one_turn_is_kept_once() -> None:
    """A re-read of the same turn must not give two nodes."""
    twice = ExtractedTraits(traits=(GOOD_ANSWER.traits[0], GOOD_ANSWER.traits[0]))
    assert len((await run_extraction(twice)).traits) == 1


async def test_the_turns_go_to_the_llm_as_delimited_data_and_the_vocabulary_as_instructions() -> (
    None
):
    """CLAUDE.md section 4: session text is data. The trait keys are in the instructions."""
    client, transport, _, _ = make_client(
        [ParsedReply(value=GOOD_ANSWER, input_tokens=1, output_tokens=1)]
    )
    await TraitExtractor(client=client, clock=FixedClock(RECORDED_AT)).extract(
        CUSTOMER_ID, TURNS, new_trace_id()
    )
    [(_, messages)] = transport.calls
    assert "frame_preference" in messages[0].content
    assert "SESSION-LINE-88#2 [customer]" in messages[1].content
    assert "Figma" not in messages[0].content


async def test_an_llm_failure_is_an_error() -> None:
    """Plan D-12: fail closed."""
    client, _, _, _ = make_client([TransportFailure(reason="timeout")] * 4)
    extractor = TraitExtractor(client=client, clock=FixedClock(RECORDED_AT))
    outcome = await extractor.extract(CUSTOMER_ID, TURNS, new_trace_id())
    assert isinstance(outcome, Err)
