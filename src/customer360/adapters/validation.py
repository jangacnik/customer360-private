# ======================================================================
# STUDY NOTES (local study branch only, not for main)
# ======================================================================
# WHAT: The one try/except around Pydantic validation: returns Ok(value) or Err(ValidationProblems
#   with a short summary, no input values).
# WHY: Error details must not carry PII into traces.
# ======================================================================

"""The one place that turns a Pydantic validation exception into an Err."""

from pydantic import TypeAdapter, ValidationError

from customer360.domain.contract.base import ContractModel
from customer360.domain.result import Err, Ok, Result


class ValidationProblems(ContractModel):
    """Field paths and error types only. Never the input values."""

    summary: str


def summarize_validation_error(error: ValidationError) -> str:
    return "; ".join(
        f"{'.'.join(str(part) for part in detail['loc'])}: {detail['type']}"
        for detail in error.errors(include_input=False, include_url=False)
    )


def validate_json_text[ValidatedType](
    adapter: TypeAdapter[ValidatedType], json_text: str
) -> Result[ValidatedType, ValidationProblems]:
    try:
        return Ok(value=adapter.validate_json(json_text))
    except ValidationError as error:
        return Err(error=ValidationProblems(summary=summarize_validation_error(error)))


def validate_data[ValidatedType](
    adapter: TypeAdapter[ValidatedType], unvalidated_value: object
) -> Result[ValidatedType, ValidationProblems]:
    try:
        return Ok(value=adapter.validate_python(unvalidated_value))
    except ValidationError as error:
        return Err(error=ValidationProblems(summary=summarize_validation_error(error)))
