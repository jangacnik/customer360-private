# ======================================================================
# STUDY NOTES (local study branch only, not for main)
# ======================================================================
# WHAT: Treat a time without a timezone as Japan time (+09:00).
# WHY: Brief 7: all times are JST. Prevents mixing naive and aware datetimes.
# ======================================================================

"""Brief 7: all times are JST (+09:00). A time without an offset is a JST time."""

from datetime import datetime, timedelta, timezone

JAPAN_STANDARD_TIME = timezone(timedelta(hours=9))


def as_japan_time(value: datetime) -> datetime:
    return value.replace(tzinfo=JAPAN_STANDARD_TIME) if value.tzinfo is None else value
