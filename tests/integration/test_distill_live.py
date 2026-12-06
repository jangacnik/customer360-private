"""D1 against the live model: the six traits of SESSION-LINE-88 (needs the key)."""

import asyncio
import json
import os
from pathlib import Path
from typing import cast

import pytest
import yaml
from dotenv import load_dotenv
from openai import AsyncOpenAI

from customer360.adapters.clock import FixedClock
from customer360.adapters.llm import OpenAiTransport, StructuredLlmClient
from customer360.adapters.redaction import Redactor
from customer360.adapters.settings import load_settings
from customer360.domain.catalog import CatalogEntry
from customer360.domain.contract.traits import DistillResult, TraitRecord
from customer360.domain.result import Err, Ok
from customer360.domain.span import new_trace_id
from customer360.sessions.session_turns import SessionTurnService
from customer360.sessions.trait_extraction import TraitExtractor
from support_llm import STEP_TIME, RecordingSink
from support_sessions import MemorySessionStore

pytestmark = [pytest.mark.cognee, pytest.mark.asyncio(loop_scope="module")]
SESSIONS = json.loads(Path("data/sessions.json").read_text(encoding="utf-8"))
EXPECTED = yaml.safe_load(Path("data/expected_results.yaml").read_text(encoding="utf-8"))
D1 = next(check for check in EXPECTED["distill_checks"] if check["id"] == "D1")["expect"]
load_dotenv(".env")
CUSTOMER_ID = "CUST-JP-1042"
SESSION_ID = "SESSION-LINE-88"


async def distill_with_the_live_model() -> DistillResult:
    match load_settings(os.environ):
        case Err(error=error):
            raise AssertionError(error)
        case Ok(value=settings):
            pass
    redactor = Redactor(hash_key=settings.pii_hash_key, secret_values=settings.secret_values)
    sink = RecordingSink()
    clock = FixedClock(STEP_TIME)
    client = StructuredLlmClient(
        transport=OpenAiTransport(AsyncOpenAI(api_key=settings.llm_api_key)),
        models=settings.models,
        trace_sink=sink,
        clock=clock,
        sleep=asyncio.sleep,
        redactor=redactor,
    )
    turns = SessionTurnService(
        store=MemorySessionStore(),
        redactor=redactor,
        catalog={"AU2090T-1A": CatalogEntry(sku="AU2090T-1A")},
        trace_sink=sink,
        clock=clock,
    )
    for raw_turn in SESSIONS[SESSION_ID]["turns"]:
        await turns.record_session_turn(CUSTOMER_ID, SESSION_ID, raw_turn)
    match await turns.read_session_turns(CUSTOMER_ID, SESSION_ID, new_trace_id()):
        case Ok(value=session_turns):
            pass
        case Err(error=error):
            raise AssertionError(error)
    match await TraitExtractor(client=client, clock=clock).extract(
        CUSTOMER_ID, session_turns, new_trace_id()
    ):
        case Ok(value=result):
            return result
        case Err(error=error):
            raise AssertionError(error)


def trait_fields(trait: TraitRecord) -> dict[str, str]:
    return {
        "trait_key": trait.trait_key,
        "source_type": trait.source_type.value,
        "speaker": trait.speaker.value,
        "source_ref": trait.source_ref,
        "status": trait.status.value,
    }


async def test_the_live_model_gives_the_traits_that_d1_expects() -> None:
    """D1: six traits with turn-level provenance, a suggestion stays one, turn 4 is out."""
    result = await distill_with_the_live_model()
    assert len(result.traits) == len(D1["traits"]["must_include"])
    for expected in D1["traits"]["must_include"]:
        wanted_fields = {
            name: wanted for name, wanted in expected.items() if name != "value_contains"
        }
        matches = [
            trait
            for trait in result.traits
            if all(trait_fields(trait)[name] == wanted for name, wanted in wanted_fields.items())
        ]
        assert matches, expected
        for name, wanted_items in expected.get("value_contains", {}).items():
            assert set(wanted_items) <= set(cast("list[str]", matches[0].value[name])), expected
    for forbidden in D1["traits"]["must_not_include"]:
        found = [
            trait
            for trait in result.traits
            if all(trait_fields(trait)[name] == wanted for name, wanted in forbidden.items())
        ]
        assert not found, forbidden
    assert set(D1["discarded_turns_must_include"]) <= {
        turn.turn_ref for turn in result.discarded_turns
    }
