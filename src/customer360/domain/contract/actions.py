"""Action requests, their params and executed actions (brief 5.3, 5.4)."""

from typing import Self

from pydantic import model_validator

from customer360.domain.contract.base import ContractModel
from customer360.domain.vocabulary import ActionType, LensType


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


class ExecutedAction(ContractModel):
    action_id: str
    idempotency_key: str
    execution_id: str
    replayed: bool
