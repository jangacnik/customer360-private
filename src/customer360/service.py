# ======================================================================
# STUDY NOTES (local study branch only, not for main)
# ======================================================================
# WHAT: CustomerMemoryService: the four public operations (ingest_event, record_session_turn,
#   distill_session, query360) and build_service, which wires every dependency.
# WHY: Composition root: the only place that knows concrete classes; features depend on protocols,
#   so tests swap in fakes.
# FITS IN: entry layer; eval runner uses it.
# ======================================================================

"""The four service operations of the brief (section 5.1), wired to their dependencies."""

import json
from collections.abc import Awaitable, Callable, Mapping
from pathlib import Path

from openai import AsyncOpenAI

from customer360.adapters.clock import Clock
from customer360.adapters.cognee_store import CogneeStore
from customer360.adapters.llm import OpenAiTransport, StructuredLlmClient
from customer360.adapters.redaction import Redactor
from customer360.adapters.settings import Settings
from customer360.domain.catalog import CatalogEntry
from customer360.domain.span import SpanSink
from customer360.executor.mock_executor import MockActionExecutor
from customer360.guards.action_flow import ActionFlow
from customer360.guards.action_parser import ActionParser
from customer360.guards.guard_model import GuardModel
from customer360.guards.pipeline import GuardPipeline
from customer360.ingestion.event_reading import EventReader
from customer360.ingestion.ingestion_service import IngestionService
from customer360.retrieval.answer_writer import AnswerWriter
from customer360.retrieval.planner import QueryPlanner
from customer360.retrieval.query_service import QueryService
from customer360.sessions.distillation import DistillService
from customer360.sessions.session_turns import SessionTurnService
from customer360.sessions.trait_extraction import TraitExtractor

CATALOG_NOTE_PREFIX = "_"


class CustomerMemoryService:
    """The operations of brief 5.1. Each one is scoped to one customer_id."""

    def __init__(
        self,
        *,
        ingestion: IngestionService,
        turns: SessionTurnService,
        distillation: DistillService,
        queries: QueryService,
    ) -> None:
        self.ingest_event = ingestion.ingest_event
        self.record_session_turn = turns.record_session_turn
        self.distill_session = distillation.distill_session
        self.query360 = queries.query360


def load_catalog(catalog_path: Path) -> Mapping[str, CatalogEntry]:
    raw_catalog = json.loads(catalog_path.read_text(encoding="utf-8"))
    return {
        sku: CatalogEntry.model_validate(entry)
        for sku, entry in raw_catalog.items()
        if not sku.startswith(CATALOG_NOTE_PREFIX)
    }


# NOTE: One StructuredLlmClient and one Redactor shared by all features. Model per purpose comes
#   from settings.
def build_service(
    *,
    settings: Settings,
    store: CogneeStore,
    executor: MockActionExecutor,
    catalog: Mapping[str, CatalogEntry],
    trace_sink: SpanSink,
    clock: Clock,
    sleep: Callable[[float], Awaitable[None]],
) -> CustomerMemoryService:
    redactor = Redactor(hash_key=settings.pii_hash_key, secret_values=settings.secret_values)
    client = StructuredLlmClient(
        transport=OpenAiTransport(AsyncOpenAI(api_key=settings.llm_api_key)),
        models=settings.models,
        trace_sink=trace_sink,
        clock=clock,
        sleep=sleep,
        redactor=redactor,
    )
    ingestion = IngestionService(
        reader=EventReader(client),
        store=store,
        redactor=redactor,
        clock=clock,
        trace_sink=trace_sink,
        catalog=catalog,
    )
    turns = SessionTurnService(
        store=store, redactor=redactor, catalog=catalog, trace_sink=trace_sink, clock=clock
    )
    distillation = DistillService(
        turns=turns,
        extractor=TraitExtractor(client=client, clock=clock),
        traits=ingestion,
        improver=store,
    )
    queries = QueryService(
        graph=store,
        turns=turns,
        planner=QueryPlanner(client),
        writer=AnswerWriter(client),
        actions=ActionFlow(
            parser=ActionParser(client),
            pipeline=GuardPipeline(
                model=GuardModel(client),
                models=settings.models,
                trace_sink=trace_sink,
                clock=clock,
            ),
            executor=executor,
            trace_sink=trace_sink,
            clock=clock,
        ),
        redactor=redactor,
        models=settings.models,
        trace_sink=trace_sink,
        clock=clock,
    )
    return CustomerMemoryService(
        ingestion=ingestion, turns=turns, distillation=distillation, queries=queries
    )
