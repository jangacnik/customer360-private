# ======================================================================
# STUDY NOTES (local study branch only, not for main)
# ======================================================================
# WHAT: Reads env vars into Settings: PII_HASH_KEY, LLM_API_KEY, model per purpose; collects every
#   *_API_KEY/*_SECRET/*_TOKEN value so redaction can mask secrets.
# ======================================================================

"""Environment settings: the model per purpose, the PII key and the secret values to redact."""

from collections.abc import Mapping

from customer360.adapters.redaction import MINIMUM_SECRET_LENGTH
from customer360.domain.contract.base import ContractModel
from customer360.domain.result import Err, Ok, Result
from customer360.domain.vocabulary import LlmPurpose

PII_HASH_KEY_NAME = "PII_HASH_KEY"
LLM_API_KEY_NAME = "LLM_API_KEY"
MODEL_NAME_BY_PURPOSE: Mapping[LlmPurpose, str] = {
    LlmPurpose.PLANNER: "MODEL_PLANNER",
    LlmPurpose.EVENT_READER: "MODEL_EXTRACT",
    LlmPurpose.DISTILL: "MODEL_EXTRACT",
    LlmPurpose.ACTION_PARSER: "MODEL_PARSE",
    LlmPurpose.ANSWER: "MODEL_ANSWER",
    LlmPurpose.GUARD: "MODEL_GUARD",
}
SECRET_NAME_SUFFIXES = ("_API_KEY", "_SECRET", "_TOKEN")


class Settings(ContractModel):
    llm_api_key: str
    pii_hash_key: str
    models: Mapping[LlmPurpose, str]
    secret_values: tuple[str, ...]


class MissingSettings(ContractModel):
    """The names of the missing variables. Never a value."""

    names: tuple[str, ...]


def find_secret_values(environment: Mapping[str, str]) -> tuple[str, ...]:
    """The value of every variable that ends in _API_KEY, _SECRET or _TOKEN (brief 6.6)."""
    secret_names = [
        name
        for name in environment
        if name.endswith(SECRET_NAME_SUFFIXES) or name == PII_HASH_KEY_NAME
    ]
    values = {environment[name] for name in secret_names}
    return tuple(sorted(value for value in values if len(value) >= MINIMUM_SECRET_LENGTH))


# ISSUE: IMPROVE_STAGES_DISABLED is not checked here. If .env lacks it, improve() runs all stages
#   and nothing fails. IMPROVE: require it (or set it in code) at start-up.
def load_settings(environment: Mapping[str, str]) -> Result[Settings, MissingSettings]:
    required_names = (
        LLM_API_KEY_NAME,
        PII_HASH_KEY_NAME,
        *dict.fromkeys(MODEL_NAME_BY_PURPOSE.values()),
    )
    missing = tuple(name for name in required_names if not environment.get(name))
    if missing:
        return Err(error=MissingSettings(names=missing))
    return Ok(
        value=Settings(
            llm_api_key=environment[LLM_API_KEY_NAME],
            pii_hash_key=environment[PII_HASH_KEY_NAME],
            models={purpose: environment[name] for purpose, name in MODEL_NAME_BY_PURPOSE.items()},
            secret_values=find_secret_values(environment),
        )
    )
