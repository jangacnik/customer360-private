# ======================================================================
# STUDY NOTES (local study branch only, not for main)
# ======================================================================
# WHAT: The Cognee adapter: reset, add_graph, session entries, improve, read_graph, one dataset
#   scope per customer.
# WHY: Isolation by construction: every call enters the customer's dataset context first.
# FITS IN: used by ingestion, sessions, distillation and query_service.
# ======================================================================

"""Typed wrapper around Cognee: one dataset per customer, add_data_points, graph reads, prune."""

# Cognee ships no type stubs, so its return values are unknown to pyright. They stop here.
# pyright: reportUnknownMemberType=false, reportUnknownVariableType=false
# pyright: reportUnknownArgumentType=false

import hashlib
from collections.abc import Mapping, Sequence
from typing import cast
from uuid import UUID

import cognee
from cognee.api.v1.session.session import get_session
from cognee.context_global_variables import set_database_global_context_variables
from cognee.infrastructure.databases.graph import get_graph_engine
from cognee.low_level import setup
from cognee.modules.data.methods.create_authorized_dataset import create_authorized_dataset
from cognee.modules.users.methods.get_default_user import get_default_user
from cognee.tasks.storage.add_data_points import add_data_points

from customer360.datapoints.base import CustomerScopedDataPoint
from customer360.domain.contract.base import ContractModel
from customer360.domain.session import ImproveSummary

BUSINESS_ID_PROPERTY = "business_id"


class CustomerScope(ContractModel):
    dataset_id: UUID
    user_id: UUID


class StoredGraph(ContractModel):
    """The graph of one customer as stored. Keys are business IDs, never Cognee UUIDs."""

    nodes: Mapping[str, Mapping[str, object]]
    edges: tuple[tuple[str, str, str], ...]
    other_node_count: int


# NOTE: Hashed name, so a customer ID with odd characters cannot collide or escape.
def dataset_name_for(customer_id: str) -> str:
    """A hash, so two different customer IDs never share a dataset."""
    return "customer_" + hashlib.sha256(customer_id.encode("utf-8")).hexdigest()[:16]


class CogneeStore:
    def __init__(self) -> None:
        self._scope_by_customer_id: dict[str, CustomerScope] = {}

    async def reset(self) -> None:
        """Run start: clear the data and the metadata, then create the tables again."""
        await cognee.prune.prune_data()
        await cognee.prune.prune_system(metadata=True)
        await setup()
        # STATE EDGE: the dataset IDs change after a prune, so the known scopes are void.
        self._scope_by_customer_id = {}

    async def add_graph(self, customer_id: str, nodes: Sequence[CustomerScopedDataPoint]) -> None:
        scope = await self._scope_for(customer_id)
        async with set_database_global_context_variables(scope.dataset_id, scope.user_id):
            await add_data_points(list(nodes))

    async def write_session_entry(self, customer_id: str, session_key: str, json_line: str) -> None:
        """Write to the session cache only. Never bridge a live session into the graph."""
        await self._scope_for(customer_id)
        await cognee.remember(
            json_line,
            dataset_name=dataset_name_for(customer_id),
            session_id=session_key,
            self_improvement=False,
        )

    async def read_session_entries(self, customer_id: str, session_key: str) -> tuple[str, ...]:
        scope = await self._scope_for(customer_id)
        async with set_database_global_context_variables(scope.dataset_id, scope.user_id):
            entries = await get_session(session_id=session_key)
        return tuple(str(entry.answer) for entry in entries)

    # NOTE: Which stages run is decided ONLY by IMPROVE_STAGES_DISABLED in the environment.
    #   persist_session_qa always runs (Cognee marks it fatal).
    async def improve_session(self, customer_id: str, session_key: str) -> ImproveSummary:
        """Run improve() on one session. Only the stages that the environment allows will run."""
        await self._scope_for(customer_id)
        outcome = await cognee.improve(
            dataset=dataset_name_for(customer_id), session_ids=[session_key]
        )
        return ImproveSummary(
            stage_statuses={str(stage.stage): str(stage.status) for stage in outcome.stages}
        )

    # NOTE: Reads the whole customer graph and maps Cognee UUIDs to business IDs. Nodes without
    #   business_id (Cognee's own output) are only counted in other_node_count.
    # IMPROVE: whole-graph read per query; fine for small customers, a real system would query the
    #   k-hop neighbourhood in the DB.
    async def read_graph(self, customer_id: str) -> StoredGraph:
        scope = await self._scope_for(customer_id)
        async with set_database_global_context_variables(scope.dataset_id, scope.user_id):
            engine = await get_graph_engine()
            raw_nodes, raw_edges = await engine.get_graph_data()
        business_id_by_node_id = {
            str(node_id): str(properties[BUSINESS_ID_PROPERTY])
            for node_id, properties in raw_nodes
            if BUSINESS_ID_PROPERTY in properties
        }
        nodes = {
            str(properties[BUSINESS_ID_PROPERTY]): dict(properties)
            for _node_id, properties in raw_nodes
            if BUSINESS_ID_PROPERTY in properties
        }
        edges = tuple(
            sorted(
                (
                    business_id_by_node_id[str(source)],
                    str(relation),
                    business_id_by_node_id[str(target)],
                )
                for source, target, relation, _properties in raw_edges
                if str(source) in business_id_by_node_id and str(target) in business_id_by_node_id
            )
        )
        return StoredGraph(
            nodes=nodes, edges=edges, other_node_count=len(raw_nodes) - len(business_id_by_node_id)
        )

    # NOTE: Scopes are cached for the run and cleared on reset (dataset IDs change after prune).
    async def _scope_for(self, customer_id: str) -> CustomerScope:
        known_scope = self._scope_by_customer_id.get(customer_id)
        if known_scope is not None:
            return known_scope
        user = await get_default_user()
        dataset = await create_authorized_dataset(dataset_name_for(customer_id), user)
        scope = CustomerScope(dataset_id=cast("UUID", dataset.id), user_id=user.id)
        # STATE EDGE: one dataset per customer, created on first use and kept for the run.
        self._scope_by_customer_id[customer_id] = scope
        return scope
