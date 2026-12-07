# ======================================================================
# STUDY NOTES (local study branch only, not for main)
# ======================================================================
# WHAT: Ok / Err result type. A business failure is returned as a value, not raised.
# WHY: CLAUDE.md 'errors are values'. Callers must handle both cases with match.
# FITS IN: every feature function returns Result[...]. Only adapters/ may use try/except.
# IMPROVE: Common Python libraries (returns, result) exist; a custom 18-line type is fine but adds
#   the 'case Ok(): pass' plumbing seen everywhere. That plumbing is about 5-8% of the source.
# ======================================================================

"""Ok / Err result type for expected business outcomes."""

from pydantic import BaseModel, ConfigDict


class Ok[ValueType](BaseModel):
    model_config = ConfigDict(frozen=True)

    value: ValueType


class Err[ErrorType](BaseModel):
    model_config = ConfigDict(frozen=True)

    error: ErrorType


# NOTE: A sealed union. Callers write `match outcome: case Ok(value=x) ... case Err(error=e) ...`.
type Result[ValueType, ErrorType] = Ok[ValueType] | Err[ErrorType]
