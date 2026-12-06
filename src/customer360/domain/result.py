"""Ok / Err result type for expected business outcomes."""

from pydantic import BaseModel, ConfigDict


class Ok[ValueType](BaseModel):
    model_config = ConfigDict(frozen=True)

    value: ValueType


class Err[ErrorType](BaseModel):
    model_config = ConfigDict(frozen=True)

    error: ErrorType


type Result[ValueType, ErrorType] = Ok[ValueType] | Err[ErrorType]
