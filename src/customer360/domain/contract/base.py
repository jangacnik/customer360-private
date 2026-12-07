# ======================================================================
# STUDY NOTES (local study branch only, not for main)
# ======================================================================
# WHAT: Base class for every contract model: frozen (immutable) and extra='forbid' (unknown fields
#   fail validation).
# WHY: Immutable data (CLAUDE.md) and strict LLM output: an LLM that adds a field fails validation
#   and gets one repair retry.
# ======================================================================

"""Base class of every contract model: frozen, unknown fields rejected."""

from pydantic import BaseModel, ConfigDict


class ContractModel(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
