"""Time references: the LLM reads an offset, code computes the date (brief 7, plan D-09)."""

from datetime import date

import pytest
from customer360.domain.time_reference import (
    DateRange,
    NamedPastMonth,
    RelativeOffset,
    resolve_time_reference,
)
from hypothesis import given
from hypothesis import strategies as strategy

from customer360.domain.vocabulary import TimeDirection, TimeReferenceKind, TimeUnit


def offset(quantity: int, unit: TimeUnit, direction: TimeDirection) -> RelativeOffset:
    return RelativeOffset(
        kind=TimeReferenceKind.RELATIVE_OFFSET, quantity=quantity, unit=unit, direction=direction
    )


def named_past_month(month: int) -> NamedPastMonth:
    return NamedPastMonth(kind=TimeReferenceKind.NAMED_PAST_MONTH, month=month)


def point(day: date) -> DateRange:
    return DateRange(start=day, end=day)


def test_two_weeks_ago_is_14_days_before_the_event_date() -> None:
    """Brief 7: 'two weeks ago' resolves against the date of the event that contains it."""
    reference = offset(2, TimeUnit.WEEK, TimeDirection.AGO)
    assert resolve_time_reference(reference, date(2024, 6, 15)) == point(date(2024, 6, 1))


def test_next_week_is_7_days_after_the_event_date() -> None:
    """Brief 7: the German chat of 2026-01-15 says the LASIK surgery is next week."""
    reference = offset(1, TimeUnit.WEEK, TimeDirection.FROM_NOW)
    assert resolve_time_reference(reference, date(2026, 1, 15)) == point(date(2026, 1, 22))


@pytest.mark.parametrize(
    ("reference", "anchor", "expected"),
    [
        (offset(3, TimeUnit.MONTH, TimeDirection.AGO), date(2024, 5, 31), date(2024, 2, 29)),
        (offset(1, TimeUnit.YEAR, TimeDirection.AGO), date(2024, 2, 29), date(2023, 2, 28)),
        (offset(10, TimeUnit.DAY, TimeDirection.FROM_NOW), date(2024, 12, 25), date(2025, 1, 4)),
        (offset(0, TimeUnit.DAY, TimeDirection.AGO), date(2024, 3, 3), date(2024, 3, 3)),
    ],
)
def test_months_and_years_keep_the_day_or_fall_back_to_the_end_of_the_month(
    reference: RelativeOffset, anchor: date, expected: date
) -> None:
    assert resolve_time_reference(reference, anchor) == point(expected)


@pytest.mark.parametrize(
    ("month", "anchor", "expected_start", "expected_end"),
    [
        (3, date(2025, 2, 10), date(2024, 3, 1), date(2024, 3, 31)),
        (3, date(2025, 5, 10), date(2025, 3, 1), date(2025, 3, 31)),
        (3, date(2025, 3, 10), date(2024, 3, 1), date(2024, 3, 31)),
        (2, date(2025, 5, 10), date(2025, 2, 1), date(2025, 2, 28)),
        (2, date(2024, 12, 1), date(2024, 2, 1), date(2024, 2, 29)),
    ],
)
def test_last_named_month_is_the_latest_whole_month_before_the_event_month(
    month: int, anchor: date, expected_start: date, expected_end: date
) -> None:
    """Brief 7: RTN-101 of 2025-02-10 says 'last March', which is March 2024."""
    resolved = resolve_time_reference(named_past_month(month), anchor)
    assert resolved == DateRange(start=expected_start, end=expected_end)


@given(
    quantity=strategy.integers(min_value=0, max_value=60),
    unit=strategy.sampled_from(list(TimeUnit)),
    anchor=strategy.dates(min_value=date(2000, 1, 1), max_value=date(2040, 12, 31)),
)
def test_ago_is_never_after_the_anchor_and_from_now_is_never_before(
    quantity: int, unit: TimeUnit, anchor: date
) -> None:
    """A past reference lies in the past and a future reference lies in the future."""
    past = resolve_time_reference(offset(quantity, unit, TimeDirection.AGO), anchor)
    future = resolve_time_reference(offset(quantity, unit, TimeDirection.FROM_NOW), anchor)
    assert past.end <= anchor <= future.start
