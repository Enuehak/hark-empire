"""Pure Korean formatting helpers for durations and deadlines.

No clock, file, or network access: callers pass every value in, so the
same inputs always produce the same string and tests need no mocking.

    from hark_tasks.timefmt import format_duration, format_deadline

    format_duration(3725)  # "1시간 2분 5초"
    format_deadline(deadline, now)  # "남은 시간: 2일 3시간" / "마감 지남: ..."
"""

import math
from datetime import datetime, timedelta

__all__ = ["format_duration", "format_deadline"]

_UNITS = ((86400, "일"), (3600, "시간"), (60, "분"), (1, "초"))


def format_duration(seconds: float) -> str:
    """Format a non-negative duration as e.g. ``"2일 3시간 4분 5초"``.

    Fractional seconds are truncated toward zero (0.9 -> "0초") so a
    countdown never overstates the time left. Zero-valued units are
    omitted, except that an all-zero duration renders as "0초".
    Raises TypeError for non-numbers (including bool) and ValueError
    for negative or non-finite values.
    """
    if isinstance(seconds, bool) or not isinstance(seconds, (int, float)):
        raise TypeError("seconds must be a number")
    if not math.isfinite(seconds) or seconds < 0:
        raise ValueError("seconds must be finite and non-negative")
    remaining = int(seconds)
    parts = []
    for size, label in _UNITS:
        value, remaining = divmod(remaining, size)
        if value:
            parts.append(f"{value}{label}")
    return " ".join(parts) if parts else "0초"


def format_deadline(deadline: datetime, now: datetime) -> str:
    """Describe ``deadline`` relative to ``now`` in Korean.

    Returns "지금 마감" at the exact deadline, "남은 시간: X" before
    it, and "마감 지남: X 초과" after it, where X is format_duration
    of the absolute gap. Both datetimes must be aware or both naive;
    mixing them raises ValueError (as datetime subtraction would).
    """
    for value in (deadline, now):
        if not isinstance(value, datetime):
            raise TypeError("deadline and now must be datetimes")
    if (deadline.tzinfo is None) != (now.tzinfo is None):
        raise ValueError("deadline and now must both be aware or both naive")
    gap: timedelta = deadline - now
    if gap == timedelta(0):
        return "지금 마감"
    if gap > timedelta(0):
        return f"남은 시간: {format_duration(gap.total_seconds())}"
    return f"마감 지남: {format_duration(-gap.total_seconds())} 초과"
