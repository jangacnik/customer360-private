# ======================================================================
# STUDY NOTES (local study branch only, not for main)
# ======================================================================
# WHAT: Per-query telemetry of Query360Result (brief 5.4): models used, LLM calls by purpose,
#   tokens, latency.
# FITS IN: built at the end of retrieval/query_service.py.
# ISSUE: tokens_used counts our calls only. Cognee's own LLM and embedding calls are not counted.
# ======================================================================

"""Per-query telemetry: models routed, LLM calls by purpose, tokens, latency (brief 5.4)."""

from customer360.domain.contract.base import ContractModel


class Telemetry(ContractModel):
    models_routed: tuple[str, ...]
    answer_llm_calls: int
    parse_llm_calls: int
    guard_llm_calls: int
    tokens_used: int
    latency_ms: int
