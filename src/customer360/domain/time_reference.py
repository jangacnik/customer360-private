# ======================================================================
# STUDY NOTES (local study branch only, not for main)
# ======================================================================
# WHAT: Relative dates from text ('two weeks ago', 'last March') and the pure functions that
#   resolve them to dates.
# WHY: Brief 3.2: resolve relative dates against the date of the event that contains them.
# FITS IN: ReadFacts.referenced_time / lasik_reference -> entity_resolution.py and
#   event_mapping.py.
# ======================================================================

"""Time references: the LLM reads an offset or a month name, code computes the date."""

import calendar
from datetime import date, timedelta
from typing import Annotated, Literal, assert_never

from pydantic import Field, NonNegativeInt

from customer360.domain.contract.base import ContractModel
from customer360.domain.vocabulary import TimeDirection, TimeReferenceKind, TimeUnit

DAYS_PER_WEEK = 7
MONTHS_PER_YEAR = 12


class RelativeOffset(ContractModel):
    """For example 'two weeks ago' or 'next week'."""

    kind: Literal[TimeReferenceKind.RELATIVE_OFFSET]
    quantity: NonNegativeInt
    unit: TimeUnit
    direction: TimeDirection


class NamedPastMonth(ContractModel):
    """For example 'last March': the latest whole month of that name before the event month."""

    kind: Literal[TimeReferenceKind.NAMED_PAST_MONTH]
    month: Annotated[int, Field(ge=1, le=12)]


# A plain union gives anyOf in the schema. The API refuses the oneOf of a discriminated union.
type TimeReference = RelativeOffset | NamedPastMonth


class DateRange(ContractModel):
    start: date
    end: date


# NOTE: Clamps the day: 31 Jan + 1 month = 28/29 Feb.
def shift_months(day: date, months: int) -> date:
    month_index = day.year * MONTHS_PER_YEAR + (day.month - 1) + months
    year, month_zero_based = divmod(month_index, MONTHS_PER_YEAR)
    month = month_zero_based + 1
    last_day_of_month = calendar.monthrange(year, month)[1]
    return date(year, month, min(day.day, last_day_of_month))


def resolve_relative_offset(offset: RelativeOffset, anchor_date: date) -> date:
    sign = -1 if offset.direction == TimeDirection.AGO else 1
    match offset.unit:
        case TimeUnit.DAY:
            return anchor_date + timedelta(days=sign * offset.quantity)
        case TimeUnit.WEEK:
            return anchor_date + timedelta(days=sign * offset.quantity * DAYS_PER_WEEK)
        case TimeUnit.MONTH:
            return shift_months(anchor_date, sign * offset.quantity)
        case TimeUnit.YEAR:
            return shift_months(anchor_date, sign * offset.quantity * MONTHS_PER_YEAR)
        case _:
            assert_never(offset.unit)


# NOTE: 'last March' = the latest March before the event month. A chat in February 2025 -> March
#   2024.
def resolve_named_past_month(named_month: NamedPastMonth, anchor_date: date) -> DateRange:
    year = anchor_date.year if named_month.month < anchor_date.month else anchor_date.year - 1
    last_day = calendar.monthrange(year, named_month.month)[1]
    return DateRange(
        start=date(year, named_month.month, 1), end=date(year, named_month.month, last_day)
    )


def resolve_time_reference(reference: TimeReference, anchor_date: date) -> DateRange:
    """Resolve against the date of the event that holds the text, never the wall clock."""
    match reference:
        case RelativeOffset():
            resolved = resolve_relative_offset(reference, anchor_date)
            return DateRange(start=resolved, end=resolved)
        case NamedPastMonth():
            return resolve_named_past_month(reference, anchor_date)
        case _:
            assert_never(reference)
