# ======================================================================
# STUDY NOTES (local study branch only, not for main)
# ======================================================================
# WHAT: query360 (brief 5.1): the read path and, in EXECUTE_ACTION mode, the action path.
# FLOW: validate IDs -> planner LLM -> read session (only if active_session_id) -> load + filter
#   graph -> traverse -> claims -> [EXECUTE_ACTION: parse, resolve, rules, guard model, execute] ->
#   answer LLM -> Query360Result.
# FITS IN: service.py exposes it; eval steps 5, 6, 8, 9.
# ======================================================================

"""query360 in READ mode: plan, walk the graph, derive claims, write the answer (brief 5.1, 6.4).

The graph of the customer comes from the dataset of the customer only, so a question can never
read another customer. The live session is read only when the caller names it.
"""

import time
from collections.abc import Mapping, Sequence
from typing import Protocol, assert_never

from customer360.adapters.clock import Clock
from customer360.adapters.cognee_store import StoredGraph
from customer360.adapters.identifiers import are_plain_identifiers
from customer360.adapters.llm import LlmError
from customer360.adapters.redaction import Redactor
from customer360.domain.contract.guard import GuardResult
from customer360.domain.contract.query_result import Claim, EdgeTraversed, Query360Result
from customer360.domain.contract.telemetry import Telemetry
from customer360.domain.contract.traits import TraitRecord
from customer360.domain.query_plan import QueryPlan
from customer360.domain.result import Err, Ok, Result
from customer360.domain.session import SessionTurn
from customer360.domain.span import Span, SpanSink, TraceId, new_span_id, new_trace_id
from customer360.domain.vocabulary import LlmPurpose, QueryIntent, QueryMode, SpanKind, Verdict
from customer360.guards.action_flow import ActionFlow, ActionOutcome
from customer360.retrieval.answer_writer import AnswerWriter
from customer360.retrieval.claims import derive_lifecycle_claims, make_claim
from customer360.retrieval.next_step import derive_next_step_claims
from customer360.retrieval.planner import QueryPlanner
from customer360.retrieval.product_matching import derive_try_on_claims
from customer360.retrieval.rx_status import derive_profile_claims
from customer360.retrieval.snapshot import CustomerSnapshot, build_snapshot
from customer360.retrieval.trait_records import read_traits
from customer360.retrieval.traversal import traverse
from customer360.sessions.session_turns import InvalidIdentifier, InvalidTurn, SessionTurnService

MILLISECONDS_PER_SECOND = 1000
READ_RATIONALE = "Read-only status lookup."


class GraphReader(Protocol):
    async def read_graph(self, customer_id: str) -> StoredGraph: ...


type QueryError = InvalidIdentifier | InvalidTurn | LlmError

READ_OUTCOME = ActionOutcome(
    proposed_actions=(),
    executed_actions=(),
    guard=GuardResult(
        verdict=Verdict.ALLOW,
        deterministic_checks_passed=True,
        guard_model_used=None,
        violation_codes=(),
        approval_reasons=(),
        action_results=(),
        rationale=READ_RATIONALE,
    ),
    parse_llm_calls=0,
    guard_llm_calls=0,
    tokens_used=0,
)


# NOTE: An action always needs prescription facts, so EXECUTE_ACTION adds the prescriptions intent.
def widen_plan_for_mode(plan: QueryPlan, mode: QueryMode) -> QueryPlan:
    """An action depends on the prescriptions, so the claims of an action request include them."""
    match mode:
        case QueryMode.READ:
            return plan
        case QueryMode.EXECUTE_ACTION:
            intents = dict.fromkeys((*plan.intents, QueryIntent.PRESCRIPTIONS))
            return plan.model_copy(update={"intents": tuple(intents)})
        case _:
            assert_never(mode)


# NOTE: Lifecycle + profile claims, plus try-on and next-step claims only when a session is active.
def assemble_claims(
    snapshot: CustomerSnapshot,
    traits: Sequence[TraitRecord],
    session_id: str | None,
    session_turns: Sequence[SessionTurn],
) -> tuple[Claim, ...]:
    profile_claims = derive_profile_claims(snapshot, traits)
    try_on_drafts = (
        derive_try_on_claims(session_id, session_turns, traits) if session_id is not None else ()
    )
    next_step_drafts = derive_next_step_claims(snapshot.customer_id, profile_claims, try_on_drafts)
    advisory_claims = tuple(make_claim(draft) for draft in [*try_on_drafts, *next_step_drafts])
    all_claims = (*derive_lifecycle_claims(snapshot), *profile_claims, *advisory_claims)
    return tuple(
        sorted(
            all_claims, key=lambda claim: (claim.subject, claim.predicate.value, str(claim.object))
        )
    )


class QueryService:
    def __init__(
        self,
        *,
        graph: GraphReader,
        turns: SessionTurnService,
        planner: QueryPlanner,
        writer: AnswerWriter,
        redactor: Redactor,
        models: Mapping[LlmPurpose, str],
        actions: ActionFlow,
        trace_sink: SpanSink,
        clock: Clock,
    ) -> None:
        self._actions = actions
        self._graph = graph
        self._turns = turns
        self._planner = planner
        self._writer = writer
        self._redactor = redactor
        self._models = models
        self._trace_sink = trace_sink
        self._clock = clock

    async def query360(
        self,
        customer_id: str,
        question: str,
        mode: QueryMode,
        active_session_id: str | None,
    ) -> Result[Query360Result, QueryError]:
        session_ids = () if active_session_id is None else (active_session_id,)
        if not are_plain_identifiers(self._redactor, customer_id, *session_ids):
            return Err(error=InvalidIdentifier())
        timer_start = time.perf_counter()
        trace_id = new_trace_id()
        # NOTE: LLM call 1 (planner).
        plan_outcome = await self._planner.plan(customer_id, question, trace_id)
        match plan_outcome:
            case Err(error=plan_error):
                return Err(error=plan_error)
            case Ok(value=planned):
                pass
            case _:
                assert_never(plan_outcome)
        session_outcome = await self._read_session(customer_id, active_session_id, trace_id)
        match session_outcome:
            case Err(error=session_error):
                return Err(error=session_error)
            case Ok(value=session_turns):
                pass
            case _:
                assert_never(session_outcome)
        # NOTE: Reads only this customer's dataset (isolation by construction, INV-2).
        stored = await self._graph.read_graph(customer_id)
        plan = widen_plan_for_mode(planned.plan, mode)
        snapshot = build_snapshot(customer_id, stored.nodes, stored.edges)
        subgraph = traverse(snapshot, plan, session_turns)
        visited = snapshot.restrict(subgraph.node_ids)
        traits = read_traits(visited)
        claims = assemble_claims(visited, traits, active_session_id, session_turns)
        self._write_retrieval_span(
            trace_id,
            customer_id,
            plan.intents,
            subgraph.node_ids,
            claims,
            bool(session_turns),
        )
        # NOTE: Guard rules get the FULL snapshot, not only the visited part, so a rule can see
        #   every order and profile.
        action_result = await self._decide_actions(
            mode,
            customer_id,
            question,
            snapshot,
            traits,
            session_turns,
            active_session_id,
            trace_id,
        )
        match action_result:
            case Err(error=action_error):
                return Err(error=action_error)
            case Ok(value=action_outcome):
                pass
            case _:
                assert_never(action_result)
        # IMPROVE: Execution already happened above. If this answer call fails, the action ran but
        #   the caller gets an error. A retry replays safely through the idempotency key, but
        #   writing the answer before executing, or returning the result without prose, would be
        #   cleaner.
        answer_outcome = await self._writer.write(customer_id, question, claims, traits, trace_id)
        match answer_outcome:
            case Err(error=answer_error):
                return Err(error=answer_error)
            case Ok(value=written):
                pass
            case _:
                assert_never(answer_outcome)
        return Ok(
            value=Query360Result(
                # ISSUE: The brief says query_id is set by the eval runner (e.g. 'Q1'). We use the
                #   trace_id.
                query_id=trace_id,
                trace_id=trace_id,
                answer=written.answer,
                nodes_visited=subgraph.node_ids,
                edges_traversed=tuple(
                    EdgeTraversed(
                        source_id=edge.source_id, relation=edge.relation, target_id=edge.target_id
                    )
                    for edge in subgraph.edges
                ),
                claims=claims,
                traits_referenced=traits,
                session_memory_hit=bool(session_turns),
                proposed_actions=action_outcome.proposed_actions,
                executed_actions=action_outcome.executed_actions,
                guard=action_outcome.guard,
                telemetry=Telemetry(
                    models_routed=self._route_models(action_outcome),
                    answer_llm_calls=1,
                    # NOTE: The planner counts as a parse call (CLAUDE.md); the action parser adds
                    #   one more.
                    parse_llm_calls=1 + action_outcome.parse_llm_calls,
                    guard_llm_calls=action_outcome.guard_llm_calls,
                    tokens_used=(
                        planned.tokens_used + written.tokens_used + action_outcome.tokens_used
                    ),
                    latency_ms=round((time.perf_counter() - timer_start) * MILLISECONDS_PER_SECOND),
                ),
            )
        )

    async def _decide_actions(
        self,
        mode: QueryMode,
        customer_id: str,
        question: str,
        snapshot: CustomerSnapshot,
        traits: Sequence[TraitRecord],
        session_turns: Sequence[SessionTurn],
        active_session_id: str | None,
        trace_id: TraceId,
    ) -> Result[ActionOutcome, LlmError]:
        """A READ request never reaches the parser, the guard or the executor."""
        match mode:
            case QueryMode.READ:
                # NOTE: INV-3: READ never reaches the parser, the guard model or the executor.
                return Ok(value=READ_OUTCOME)
            case QueryMode.EXECUTE_ACTION:
                return await self._actions.decide_and_execute_actions(
                    customer_id,
                    question,
                    snapshot,
                    traits,
                    session_turns,
                    active_session_id,
                    trace_id,
                )
            case _:
                assert_never(mode)

    def _route_models(self, action_outcome: ActionOutcome) -> tuple[str, ...]:
        purposes = {LlmPurpose.PLANNER, LlmPurpose.ANSWER}
        if action_outcome.parse_llm_calls:
            purposes.add(LlmPurpose.ACTION_PARSER)
        if action_outcome.guard_llm_calls:
            purposes.add(LlmPurpose.GUARD)
        return tuple(sorted({self._models[purpose] for purpose in purposes}))

    async def _read_session(
        self, customer_id: str, session_id: str | None, trace_id: TraceId
    ) -> Result[tuple[SessionTurn, ...], InvalidTurn | InvalidIdentifier]:
        if session_id is None:
            return Ok(value=())
        return await self._turns.read_session_turns(customer_id, session_id, trace_id)

    def _write_retrieval_span(
        self,
        trace_id: TraceId,
        customer_id: str,
        intents: Sequence[QueryIntent],
        node_ids: Sequence[str],
        claims: Sequence[Claim],
        session_memory_hit: bool,
    ) -> None:
        self._trace_sink.write(
            Span(
                trace_id=trace_id,
                span_id=new_span_id(),
                name=SpanKind.RETRIEVAL,
                start_time=self._clock.now(),
                duration_ms=0,
                attributes={
                    "customer_id": customer_id,
                    "intents": tuple(intent.value for intent in intents),
                    "node_count": len(node_ids),
                    "claim_count": len(claims),
                    "session_memory_hit": session_memory_hit,
                },
            )
        )
