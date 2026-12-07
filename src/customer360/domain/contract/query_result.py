# ======================================================================
# STUDY NOTES (local study branch only, not for main)
# ======================================================================
# WHAT: Query360Result (brief 5.4), Claim and EdgeTraversed.
# FITS IN: the return value of query360. The eval runner checks its structured fields, never
#   `answer`.
# ======================================================================

"""The query360 result: subgraph and claims (brief 5.4, 5.5)."""

from customer360.domain.contract.actions import ActionRequest, ExecutedAction
from customer360.domain.contract.base import ContractModel
from customer360.domain.contract.guard import GuardResult
from customer360.domain.contract.telemetry import Telemetry
from customer360.domain.contract.traits import TraitRecord
from customer360.domain.span import TraceId
from customer360.domain.vocabulary import EdgeRelation, Predicate

# ISSUE: The eval compares claim objects with ==. In Python False == 0 and True == 1, but the brief
#   says booleans compare as booleans. Harmless while claims return real bools.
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
    # ISSUE: query_service.py sets query_id to the trace_id. The brief example says the runner sets
    #   it (e.g. 'Q1'). No check depends on it.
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
