# ======================================================================
# STUDY NOTES (local study branch only, not for main)
# ======================================================================
# WHAT: Clock protocol with FixedClock and SteppedClock.
# WHY: CLAUDE.md: src/ never reads the wall clock. The eval moves the clock to each step's time
#   from expected_results, so warranty and recorded_at are deterministic.
# ======================================================================

"""Injected clock. The only source of "now" in the service."""

from datetime import datetime
from typing import Protocol


class Clock(Protocol):
    def now(self) -> datetime: ...


class FixedClock:
    """Returns one injected time. The runner makes a new one for each step time."""

    def __init__(self, fixed_time: datetime) -> None:
        if fixed_time.utcoffset() is None:
            message = "FixedClock needs a time with a UTC offset"
            raise ValueError(message)
        self._fixed_time = fixed_time

    def now(self) -> datetime:
        return self._fixed_time


class SteppedClock:
    """A clock that the runner moves from one step time to the next. No wall clock."""

    def __init__(self, first_time: datetime) -> None:
        if first_time.utcoffset() is None:
            message = "SteppedClock needs a time with a UTC offset"
            raise ValueError(message)
        self._current_time = first_time

    def move_to(self, next_time: datetime) -> None:
        # STATE EDGE: the runner moves the injected time between the steps of the brief.
        self._current_time = next_time

    def now(self) -> datetime:
        return self._current_time
