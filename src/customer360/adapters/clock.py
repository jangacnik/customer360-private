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
