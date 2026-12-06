"""What the answer LLM writes: a text, and nothing else."""

from customer360.domain.contract.base import ContractModel


class AnswerText(ContractModel):
    answer: str
