# ======================================================================
# STUDY NOTES (local study branch only, not for main)
# ======================================================================
# WHAT: guards/ implements the EXECUTE_ACTION path: action parser LLM -> code resolves IDs -> 7
#   deterministic rules -> guard model (escalate only) -> verdict -> mock executor only on ALLOW.
# ======================================================================

"""Action guard pipeline: parser output to verdict."""
