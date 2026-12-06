"""Per-query telemetry: models routed, LLM calls by purpose, tokens, latency (brief 5.4)."""

from customer360.domain.contract.base import ContractModel


class Telemetry(ContractModel):
    models_routed: tuple[str, ...]
    answer_llm_calls: int
    parse_llm_calls: int
    guard_llm_calls: int
    tokens_used: int
    latency_ms: int
