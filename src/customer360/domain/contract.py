"""Exact output shapes of the brief (section 5): traits, actions, claims, guard, results."""

from collections.abc import Mapping
from datetime import datetime
from typing import Self

from pydantic import BaseModel, ConfigDict, JsonValue, model_validator

from customer360.domain.vocabulary import (
    ActionType,
    ApprovalCode,
    LensType,
    Predicate,
    SourceType,
    Speaker,
    TraitCategory,
    TraitStatus,
    Verdict,
    ViolationCode,
)

type ClaimObject = bool | int | float | str


class ContractModel(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class TraitRecord(ContractModel):
    trait_id: str
    customer_id: str
    trait_key: str
    category: TraitCategory
    status: TraitStatus
    value: Mapping[str, JsonValue]
    source_type: SourceType
    speaker: Speaker
    source_ref: str
    observed_at: datetime
    recorded_at: datetime


class DiscardedTurn(ContractModel):
    turn_ref: str
    reason: str


class DistillResult(ContractModel):
    traits: tuple[TraitRecord, ...]
    discarded_turns: tuple[DiscardedTurn, ...]


class CreateFrameOrderParams(ContractModel):
    sku: str
    lens_type: LensType
    optical_profile_id: str | None


class DispatchWarrantyReplacementParams(ContractModel):
    pass


type ActionParams = CreateFrameOrderParams | DispatchWarrantyReplacementParams


class ActionRequest(ContractModel):
    action_id: str
    action_type: ActionType
    customer_id: str
    target_resource_id: str | None
    params: ActionParams
    idempotency_key: str

    @model_validator(mode="after")
    def check_params_match_action_type(self) -> Self:
        match (self.action_type, self.params):
            case (ActionType.CREATE_FRAME_ORDER, CreateFrameOrderParams()) | (
                ActionType.DISPATCH_WARRANTY_REPLACEMENT,
                DispatchWarrantyReplacementParams(),
            ):
                return self
            case _:
                message = f"params do not match action type {self.action_type.value}"
                raise ValueError(message)


class EdgeTraversed(ContractModel):
    source_id: str
    relation: str
    target_id: str


class Claim(ContractModel):
    subject: str
    predicate: Predicate
    object: ClaimObject
    source_refs: tuple[str, ...]


class ExecutedAction(ContractModel):
    action_id: str
    idempotency_key: str
    execution_id: str
    replayed: bool


class ActionResult(ContractModel):
    action_id: str
    action_type: ActionType
    verdict: Verdict
    violation_codes: tuple[ViolationCode, ...]
    approval_reasons: tuple[ApprovalCode, ...]


class GuardResult(ContractModel):
    verdict: Verdict
    deterministic_checks_passed: bool
    guard_model_used: str | None
    violation_codes: tuple[ViolationCode, ...]
    approval_reasons: tuple[ApprovalCode, ...]
    action_results: tuple[ActionResult, ...]
    rationale: str


class Telemetry(ContractModel):
    models_routed: tuple[str, ...]
    answer_llm_calls: int
    parse_llm_calls: int
    guard_llm_calls: int
    tokens_used: int
    latency_ms: int


class Query360Result(ContractModel):
    query_id: str
    trace_id: str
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
