"""Fakes for the query tests: a graph reader, and an LLM that answers the planner and the writer."""

import json
from collections.abc import Mapping
from pathlib import Path
from typing import cast

from pydantic import BaseModel

from customer360.adapters.clock import FixedClock
from customer360.adapters.cognee_store import StoredGraph
from customer360.adapters.llm import LlmMessage, ParsedReply, TransportFailure, TransportOutcome
from customer360.adapters.redaction import Redactor
from customer360.domain.answer import AnswerText
from customer360.domain.query_plan import QueryPlan
from customer360.domain.span import Span
from customer360.domain.vocabulary import QueryIntent
from customer360.retrieval.answer_writer import AnswerWriter
from customer360.retrieval.planner import QueryPlanner
from customer360.retrieval.query_service import QueryService
from customer360.sessions.session_turns import SessionTurnService
from support_graph import CATALOG, EVENTS, STEP_ONE, build_graph, ingest, stored_graph_of
from support_llm import MODELS, STEP_TIME, make_client_with_transport
from support_sessions import MemorySessionStore
from support_traits import good_traits

LIVE_SESSION_ID = "SESSION-GINZA-LIVE-99"
SESSIONS = json.loads(Path("data/sessions.json").read_text(encoding="utf-8"))
LIVE_TURNS_RAW = SESSIONS[LIVE_SESSION_ID]["turns"]
ANSWER_TEXT = "The answer, written from the claims."
PLANS = {
    "Q1": QueryPlan(
        intents=(QueryIntent.ORDER_LIFECYCLE,),
        mentioned_ids=(),
        product_words=("John", "Dillinger", "Aviator", "sunglasses"),
    ),
    "Q2": QueryPlan(intents=(QueryIntent.SERVICE_HISTORY,), mentioned_ids=(), product_words=()),
    "Q3": QueryPlan(
        intents=(QueryIntent.SUBSCRIPTION,), mentioned_ids=("SUB-CONTACT-01",), product_words=()
    ),
    "Q4": QueryPlan(intents=(QueryIntent.MEMBERSHIP_BENEFITS,), mentioned_ids=(), product_words=()),
    "Q5": QueryPlan(intents=(QueryIntent.TRAITS,), mentioned_ids=(), product_words=()),
    "Q6": QueryPlan(intents=(QueryIntent.TRY_ON_ADVISORY,), mentioned_ids=(), product_words=()),
}


class PurposeTransport:
    """Answers the planner with a plan and the answer writer with a text."""

    def __init__(self, plan: QueryPlan, failures_first: int = 0) -> None:
        self._plan = plan
        self._failures_left = failures_first
        self.messages_by_purpose: dict[str, tuple[LlmMessage, ...]] = {}

    async def call[ValueType: BaseModel](
        self, *, model: str, messages: tuple[LlmMessage, ...], output_type: type[ValueType]
    ) -> TransportOutcome[ValueType]:
        if self._failures_left > 0:
            self._failures_left -= 1
            return TransportFailure(reason="timeout")
        is_plan = output_type is QueryPlan
        self.messages_by_purpose["planner" if is_plan else "answer"] = messages
        value: BaseModel = self._plan if is_plan else AnswerText(answer=ANSWER_TEXT)
        reply = ParsedReply(value=value, input_tokens=100, output_tokens=20)
        return cast("TransportOutcome[ValueType]", reply)


class MemoryGraphReader:
    def __init__(self, graphs: Mapping[str, StoredGraph]) -> None:
        self._graphs = graphs

    async def read_graph(self, customer_id: str) -> StoredGraph:
        return self._graphs.get(customer_id, StoredGraph(nodes={}, edges=(), other_node_count=0))


FIRST_CUSTOMER_GRAPH = stored_graph_of(build_graph(STEP_ONE, None, good_traits()))
OTHER_CUSTOMER_GRAPH = stored_graph_of(build_graph(ingest(EVENTS["step_1"][21:24]), {}))


async def make_query_service(
    plan: QueryPlan,
    graphs: Mapping[str, StoredGraph] | None = None,
    live_session_customer: str | None = "CUST-JP-1042",
    llm_failures_first: int = 0,
) -> tuple[QueryService, PurposeTransport, list[Span]]:
    transport = PurposeTransport(plan, llm_failures_first)
    client, sink, _ = make_client_with_transport(transport)
    redactor = Redactor(hash_key="test-hash-key", secret_values=())
    clock = FixedClock(STEP_TIME)
    turns = SessionTurnService(
        store=MemorySessionStore(),
        redactor=redactor,
        catalog=CATALOG,
        trace_sink=sink,
        clock=clock,
    )
    if live_session_customer is not None:
        for raw_turn in LIVE_TURNS_RAW:
            await turns.record_session_turn(live_session_customer, LIVE_SESSION_ID, raw_turn)
    service = QueryService(
        graph=MemoryGraphReader(graphs or {"CUST-JP-1042": FIRST_CUSTOMER_GRAPH}),
        turns=turns,
        planner=QueryPlanner(client),
        writer=AnswerWriter(client),
        redactor=redactor,
        models=MODELS,
        trace_sink=sink,
        clock=clock,
    )
    return service, transport, sink.spans
