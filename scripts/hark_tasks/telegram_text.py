"""Pure helper for splitting long reminder text into Telegram-sized pieces.

Telegram rejects a message longer than 4096 UTF-16 code units (an emoji
outside the BMP counts as two), and ``scheduler.run_schedule`` therefore
drops an over-long reminder instead of sending it.  Callers that would
rather deliver the whole reminder can split it first and send each piece
in order::

    from hark_tasks.telegram_text import split_telegram_message

    for piece in split_telegram_message(long_reminder):
        send(piece)

No I/O, clock, or global state: the same inputs always give the same list.
"""

__all__ = ["split_telegram_message"]


def _char_units(char: str) -> int:
    """UTF-16 code units for one character (2 above the BMP, else 1)."""
    return 2 if ord(char) > 0xFFFF else 1


def split_telegram_message(text: str, limit: int = 4096) -> list[str]:
    """Split ``text`` into non-empty pieces of at most ``limit`` UTF-16 units.

    ``"".join(pieces)`` reproduces ``text`` exactly: nothing is dropped,
    added, or reordered, so a caller can send the pieces back to back.
    When a piece must break, the break prefers the last whitespace inside
    the window (kept at the end of the piece) provided that whitespace is
    at least halfway through the window; otherwise the piece is cut at
    the limit, even mid-word, rather than emitting a tiny piece.

    Empty text yields ``[]`` (Telegram cannot send an empty message).
    Raises ``TypeError`` for non-string text or a non-integer limit
    (including bool) and ``ValueError`` for ``limit < 1`` or a single
    character wider than ``limit`` (e.g. an emoji with ``limit=1``).
    """
    if not isinstance(text, str):
        raise TypeError("text must be a string")
    if isinstance(limit, bool) or not isinstance(limit, int):
        raise TypeError("limit must be an integer")
    if limit < 1:
        raise ValueError("limit must be at least 1")
    pieces: list[str] = []
    start = 0
    while start < len(text):
        units = 0
        end = start
        last_break = -1  # index just after the last whitespace in window
        last_break_units = 0
        while end < len(text) and units + _char_units(text[end]) <= limit:
            units += _char_units(text[end])
            end += 1
            if text[end - 1].isspace():
                last_break = end
                last_break_units = units
        if end == start:
            raise ValueError("a single character exceeds limit")
        if end < len(text) and last_break > start and last_break_units * 2 >= limit:
            end = last_break
        pieces.append(text[start:end])
        start = end
    return pieces
