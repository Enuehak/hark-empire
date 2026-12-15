"""Pure interval parsing and fixed-grid schedule arithmetic.

No clock, file, or network access: callers pass every value in, so the
same inputs always produce the same result and tests need no mocking.

    from hark_tasks.intervals import missed_runs, next_run_after, parse_interval

    parse_interval("1시간 30분")          # timedelta(hours=1, minutes=30)
    parse_interval("1h30m")               # timedelta(hours=1, minutes=30)
    next_run_after(anchor, interval, now) # first grid time strictly after now
    missed_runs(anchor, interval, now)    # grid times at or before now
"""

import re
from datetime import datetime, timedelta
from decimal import ROUND_HALF_EVEN, Decimal

__all__ = ["missed_runs", "next_run_after", "parse_interval"]

# Longest spellings first so "ms"/"min" win over the bare "m" prefix.
_UNITS = {
    "일": timedelta(days=1),
    "day": timedelta(days=1),
    "days": timedelta(days=1),
    "d": timedelta(days=1),
    "시간": timedelta(hours=1),
    "hour": timedelta(hours=1),
    "hours": timedelta(hours=1),
    "hr": timedelta(hours=1),
    "hrs": timedelta(hours=1),
    "h": timedelta(hours=1),
    "분": timedelta(minutes=1),
    "minute": timedelta(minutes=1),
    "minutes": timedelta(minutes=1),
    "min": timedelta(minutes=1),
    "mins": timedelta(minutes=1),
    "m": timedelta(minutes=1),
    "초": timedelta(seconds=1),
    "second": timedelta(seconds=1),
    "seconds": timedelta(seconds=1),
    "sec": timedelta(seconds=1),
    "secs": timedelta(seconds=1),
    "s": timedelta(seconds=1),
    "밀리초": timedelta(milliseconds=1),
    "millisecond": timedelta(milliseconds=1),
    "milliseconds": timedelta(milliseconds=1),
    "ms": timedelta(milliseconds=1),
}
_UNIT_PATTERN = "|".join(sorted(_UNITS, key=len, reverse=True))
_COMPONENT = re.compile(rf"(\d+(?:\.\d+)?|\.\d+)\s*({_UNIT_PATTERN})", re.IGNORECASE)


def parse_interval(text: str) -> timedelta:
    """Parse a compound interval such as ``"1h30m"`` or ``"2일 3시간"``.

    Each component is a non-negative number followed by a unit (English
    or Korean); components may be separated by whitespace or commas.
    A unit size may appear only once, so ``"1h 2h"`` is rejected as a
    likely typo instead of being silently summed. The total must be
    positive. Raises TypeError for non-strings and ValueError for empty,
    unit-less, negative, zero, duplicated, or unparsable text.
    """
    if not isinstance(text, str):
        raise TypeError("interval text must be a string")
    rest = text.strip()
    if not rest:
        raise ValueError("interval text must not be empty")
    total = timedelta(0)
    seen: set[timedelta] = set()
    while rest:
        match = _COMPONENT.match(rest)
        if match is None:
            raise ValueError(f"invalid interval: {text!r}")
        amount, unit = match.groups()
        size = _UNITS[unit.lower()]
        if size in seen:
            raise ValueError(f"duplicate unit in interval: {text!r}")
        seen.add(size)
        try:
            # Decimal keeps "0.1h" exact instead of float-rounding it.
            micros = Decimal(size // timedelta(microseconds=1)) * Decimal(amount)
            total += timedelta(
                microseconds=int(micros.to_integral_value(rounding=ROUND_HALF_EVEN))
            )
        except OverflowError:
            raise ValueError(f"interval too large: {text!r}") from None
        rest = rest[match.end() :].strip()
        if rest.startswith(","):
            rest = rest[1:].strip()
            if not rest:
                raise ValueError(f"invalid interval: {text!r}")
    if total <= timedelta(0):
        raise ValueError("interval must be positive")
    return total


def _validate_grid(anchor: datetime, interval: timedelta, now: datetime) -> None:
    for value in (anchor, now):
        if not isinstance(value, datetime):
            raise TypeError("anchor and now must be datetimes")
    if not isinstance(interval, timedelta):
        raise TypeError("interval must be a timedelta")
    if interval <= timedelta(0):
        raise ValueError("interval must be positive")
    if (anchor.tzinfo is None) != (now.tzinfo is None):
        raise ValueError("anchor and now must both be aware or both naive")


def next_run_after(anchor: datetime, interval: timedelta, now: datetime) -> datetime:
    """Return the first ``anchor + k * interval`` (k >= 0) strictly after ``now``.

    The grid never drifts: a slow or skipped run does not shift later
    runs, unlike sleeping one interval after each completion. Before
    the anchor the anchor itself is next. Both datetimes must be aware
    or both naive; a result past ``datetime.max`` raises OverflowError.
    """
    _validate_grid(anchor, interval, now)
    if now < anchor:
        return anchor
    steps = (now - anchor) // interval + 1
    return anchor + steps * interval


def missed_runs(anchor: datetime, interval: timedelta, now: datetime) -> int:
    """Count grid times ``anchor + k * interval`` at or before ``now``.

    Zero before the anchor. Callers that coalesce a backlog into one
    catch-up run can compare this with how many runs they performed.
    """
    _validate_grid(anchor, interval, now)
    if now < anchor:
        return 0
    return (now - anchor) // interval + 1
