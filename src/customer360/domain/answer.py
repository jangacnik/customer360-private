# ======================================================================
# STUDY NOTES (local study branch only, not for main)
# ======================================================================
# WHAT: The schema of the answer LLM's output: one text field.
# FITS IN: retrieval/answer_writer.py. Tests never assert on this text, only on claims.
# ======================================================================

"""What the answer LLM writes: a text, and nothing else."""

from customer360.domain.contract.base import ContractModel


class AnswerText(ContractModel):
    answer: str
