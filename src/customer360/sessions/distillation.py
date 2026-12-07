# ======================================================================
# STUDY NOTES (local study branch only, not for main)
# ======================================================================
# WHAT: distill_session (brief 5.1): read session -> extract traits (1 LLM call) -> save traits to
#   the customer graph -> improve() on a cleaned derived session.
# WHY (improve choice, brief 4 option a): improve() on defaults writes raw text, small talk, LLM
#   lessons and inferred preferences into permanent memory with no provenance. We give it only the
#   kept turns, redacted and tagged; 8 of 9 stages are disabled by env; retrieval drops every
#   Cognee-generated node.
# FITS IN: eval step 3 (D1).
# ======================================================================

"""distill_session: own extraction, traits into the graph, improve() on a cleaned session.


This is brief option (a). improve() reads only a derived session that holds the kept turns, tagged
with their trait keys and redacted. Small talk never enters it. The live session is never improved.
"""

from collections.abc import Sequence
from typing import Protocol

from customer360.adapters.llm import LlmError
from customer360.domain.contract.base import ContractModel
from customer360.domain.contract.traits import DistillResult, TraitRecord
from customer360.domain.result import Err, Ok, Result
from customer360.domain.session import DerivedTurn, ImproveSummary, SessionTurn
from customer360.domain.span import new_trace_id
from customer360.domain.vocabulary import TraitKey
from customer360.ingestion.event_mapping import MappingError
from customer360.ingestion.ingestion_service import StoredTraits
from customer360.sessions.session_turns import (
    InvalidIdentifier,
    InvalidTurn,
    SessionEntryStore,
    SessionTurnService,
    make_session_key,
)
from customer360.sessions.trait_extraction import TraitExtractor

# NOTE: The cleaned copy lives under '<customer>:<session>:distilled'. The live session key is
#   never passed to improve().
DERIVED_SESSION_SUFFIX = ":distilled"


class SessionImprover(SessionEntryStore, Protocol):
    async def improve_session(self, customer_id: str, session_key: str) -> ImproveSummary: ...


class TraitStore(Protocol):
    async def store_traits(
        self, customer_id: str, traits: Sequence[TraitRecord]
    ) -> Result[StoredTraits, MappingError]: ...


class NoTurnsToDistill(ContractModel):
    """The session has no turn for this customer."""


type DistillError = NoTurnsToDistill | InvalidTurn | InvalidIdentifier | LlmError | MappingError


# NOTE: Keeps only turns that are the source of at least one trait. Small talk (turn #4) never
#   reaches improve().
def build_derived_turns(
    session_turns: Sequence[SessionTurn], traits: Sequence[TraitRecord]
) -> tuple[DerivedTurn, ...]:
    """Only the turns that are the source of a trait. Small talk is left out."""
    derived: list[DerivedTurn] = []
    for turn in session_turns:
        trait_keys = sorted(
            (TraitKey(trait.trait_key) for trait in traits if trait.source_ref == turn.turn_ref),
            key=lambda trait_key: trait_key.value,
        )
        if trait_keys:
            derived.append(
                DerivedTurn(
                    turn_ref=turn.turn_ref,
                    observed_at=turn.observed_at,
                    speaker=turn.speaker,
                    text=turn.text,
                    trait_keys=tuple(trait_keys),
                )
            )
    return tuple(derived)


class DistillService:
    def __init__(
        self,
        *,
        turns: SessionTurnService,
        extractor: TraitExtractor,
        traits: TraitStore,
        improver: SessionImprover,
    ) -> None:
        self._turns = turns
        self._extractor = extractor
        self._traits = traits
        self._improver = improver

    async def distill_session(
        self, customer_id: str, session_id: str
    ) -> Result[DistillResult, DistillError]:
        trace_id = new_trace_id()
        match await self._turns.read_session_turns(customer_id, session_id, trace_id):
            case Err(error=read_error):
                return Err(error=read_error)
            case Ok(value=session_turns):
                pass
        if not session_turns:
            return Err(error=NoTurnsToDistill())
        match await self._extractor.extract(customer_id, session_turns, trace_id):
            case Err(error=llm_error):
                return Err(error=llm_error)
            case Ok(value=distill_result):
                pass
        # NOTE: Traits are saved before improve(). If the LLM call failed earlier, nothing is saved
        #   and improve() does not run.
        match await self._traits.store_traits(customer_id, distill_result.traits):
            case Err(error=store_error):
                return Err(error=store_error)
            case Ok():
                pass
        await self._improve_derived_session(
            customer_id, session_id, build_derived_turns(session_turns, distill_result.traits)
        )
        return Ok(value=distill_result)

    async def _improve_derived_session(
        self, customer_id: str, session_id: str, derived_turns: Sequence[DerivedTurn]
    ) -> None:
        if not derived_turns:
            return
        derived_key = f"{make_session_key(customer_id, session_id)}{DERIVED_SESSION_SUFFIX}"
        known_entries = await self._improver.read_session_entries(customer_id, derived_key)
        # NOTE: The derived session is written once; a second distill does not duplicate its
        #   entries (INV-1 style idempotency).
        if not known_entries:
            for derived_turn in derived_turns:
                await self._improver.write_session_entry(
                    customer_id, derived_key, derived_turn.model_dump_json()
                )
        # ISSUE: The returned ImproveSummary (stage statuses) is thrown away. If
        #   IMPROVE_STAGES_DISABLED is missing from .env, distill_sessions and
        #   update_user_preferences run silently.
        # IMPROVE: check persist_session_qa == completed and every other stage == skipped, return
        #   an Err otherwise, and write the statuses to a span. Also set the stage list in code,
        #   not only in .env.
        await self._improver.improve_session(customer_id, derived_key)
