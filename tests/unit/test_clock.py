"""Injected clock: the only source of "now" (brief 3.2)."""

from datetime import datetime

import pytest

from customer360.adapters.clock import Clock, FixedClock

STEP_TIME = datetime.fromisoformat("2026-12-03T14:12:00+09:00")


def read_now(clock: Clock) -> datetime:
    return clock.now()


def test_fixed_clock_returns_the_injected_time_every_time() -> None:
    """Brief 3.2: inject a clock; never read the wall clock."""
    clock = FixedClock(STEP_TIME)
    assert read_now(clock) == STEP_TIME
    assert read_now(clock) == STEP_TIME


def test_fixed_clock_rejects_a_time_without_offset() -> None:
    """Brief 7: all times are JST (+09:00); a naive time is a bug."""
    with pytest.raises(ValueError, match="offset"):
        FixedClock(datetime(2026, 12, 3, 14, 12))  # the test needs a naive time
