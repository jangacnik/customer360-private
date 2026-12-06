"""Result type: business failures are values (CLAUDE.md section 3)."""

from typing import assert_never

import pytest
from pydantic import ValidationError

from customer360.domain.result import Err, Ok, Result


def describe_result(outcome: Result[int, str]) -> str:
    match outcome:
        case Ok(value=value):
            return f"ok:{value}"
        case Err(error=error):
            return f"err:{error}"
        case _:
            assert_never(outcome)


def test_ok_holds_value_and_matches_ok_branch() -> None:
    assert describe_result(Ok(value=3)) == "ok:3"


def test_err_holds_error_and_matches_err_branch() -> None:
    assert describe_result(Err(error="not found")) == "err:not found"


def test_result_is_immutable() -> None:
    outcome = Ok(value=3)
    with pytest.raises(ValidationError):
        outcome.value = 4  # type: ignore[misc]  # the test proves that assignment fails
