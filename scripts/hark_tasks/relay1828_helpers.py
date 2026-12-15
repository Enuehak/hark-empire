"""Small pure boundary helpers for hark_tasks (T1).

No I/O, no clock, no global state: callers pass values in and get
normalized values back, so every edge case is unit-testable.
"""

from __future__ import annotations

from typing import Iterable, Optional, Union


def normalize_tags(tags: Optional[Union[str, Iterable[str]]] = None) -> list:
    """Return stripped, de-duplicated tags in first-seen order.

    ``None`` means no tags. A single string is treated as one tag
    (not iterated character by character). Blank tags are dropped.
    Non-string tags raise ``TypeError`` so bad input fails loudly
    instead of being silently stored.
    """
    if tags is None:
        return []
    if isinstance(tags, str):
        tags = [tags]
    result: list = []
    for tag in tags:
        if not isinstance(tag, str):
            raise TypeError("tags must be str")
        cleaned = tag.strip()
        if cleaned and cleaned not in result:
            result.append(cleaned)
    return result


def clamp_limit(limit, default: int = 50, maximum: int = 1000) -> int:
    """Clamp a caller-supplied page/result limit to ``[1, maximum]``.

    ``None``, booleans, and non-integer values fall back to
    ``default`` (itself clamped), so a malformed limit can neither
    disable pagination nor request an unbounded result set.
    """
    if maximum < 1:
        raise ValueError("maximum must be >= 1")
    fallback = min(max(int(default), 1), maximum)
    if limit is None or isinstance(limit, bool) or not isinstance(limit, int):
        return fallback
    return min(max(limit, 1), maximum)
