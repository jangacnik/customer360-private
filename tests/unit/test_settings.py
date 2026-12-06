"""Settings: the model per purpose, the PII key and the secret values (brief 6.6, INV-7)."""

from customer360.adapters.settings import MissingSettings, load_settings
from customer360.domain.result import Err, Ok
from customer360.domain.vocabulary import LlmPurpose

ENVIRONMENT = {
    "LLM_API_KEY": "key-value-0001",
    "PII_HASH_KEY": "hash-value-0002",
    "MODEL_PARSE": "model-parse",
    "MODEL_GUARD": "model-guard",
    "MODEL_EXTRACT": "model-extract",
    "MODEL_PLANNER": "model-planner",
    "MODEL_ANSWER": "model-answer",
    "OTHER_SERVICE_TOKEN": "token-value-0003",
    "SHORT_SECRET": "tiny",
    "SYSTEM_ROOT_DIRECTORY": "C:/c360/system",
}


def test_each_purpose_gets_its_model_from_the_environment() -> None:
    """Brief 6.6: a model per purpose, taken from the environment."""
    match load_settings(ENVIRONMENT):
        case Ok(value=settings):
            assert settings.models[LlmPurpose.PLANNER] == "model-planner"
            assert settings.models[LlmPurpose.EVENT_READER] == "model-extract"
            assert settings.models[LlmPurpose.DISTILL] == "model-extract"
            assert settings.models[LlmPurpose.ACTION_PARSER] == "model-parse"
            assert settings.models[LlmPurpose.ANSWER] == "model-answer"
            assert settings.models[LlmPurpose.GUARD] == "model-guard"
        case Err(error=error):
            raise AssertionError(error)


def test_secret_values_are_the_long_values_of_key_secret_and_token_variables() -> None:
    """INV-7: values of *_API_KEY, *_SECRET and *_TOKEN variables, 8 characters or more."""
    match load_settings(ENVIRONMENT):
        case Ok(value=settings):
            assert set(settings.secret_values) == {
                "key-value-0001",
                "hash-value-0002",
                "token-value-0003",
            }
        case Err(error=error):
            raise AssertionError(error)


def test_missing_variables_are_named_and_no_value_is_in_the_error() -> None:
    """CLAUDE.md section 6: the error names the variables, never a value."""
    environment = {name: value for name, value in ENVIRONMENT.items() if name != "MODEL_GUARD"}
    environment["LLM_API_KEY"] = ""
    outcome = load_settings(environment)
    assert outcome == Err(error=MissingSettings(names=("LLM_API_KEY", "MODEL_GUARD")))
