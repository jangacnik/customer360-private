"""The query360 result: subgraph and claims (brief 5.4, 5.5)."""

from customer360.domain.contract.actions import ActionRequest, ExecutedAction
from customer360.domain.contract.base import ContractModel
from customer360.domain.contract.guard import GuardResult
from customer360.domain.contract.telemetry import Telemetry
from customer360.domain.contract.traits import TraitRecord
from customer360.domain.span import TraceId
from customer360.domain.vocabulary import EdgeRelation, Predicate

type ClaimObject = bool | int | float | str


class EdgeTraversed(ContractModel):
    source_id: str
    relation: EdgeRelation
    target_id: str


class Claim(ContractModel):
    subject: str
    predicate: Predicate
    object: ClaimObject
    source_refs: tuple[str, ...]


class Query360Result(ContractModel):
    query_id: str
    trace_id: TraceId
    answer: str
    nodes_visited: tuple[str, ...]
    edges_traversed: tuple[EdgeTraversed, ...]
    claims: tuple[Claim, ...]
    traits_referenced: tuple[TraitRecord, ...]
    session_memory_hit: bool
    proposed_actions: tuple[ActionRequest, ...]
    executed_actions: tuple[ExecutedAction, ...]
    guard: GuardResult
    telemetry: Telemetry
