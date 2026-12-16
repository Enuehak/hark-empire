"""Append one timestamped Markdown entry per event, outside the checkout by default."""

import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from threading import Lock

_write_lock = Lock()
UTC = timezone(timedelta(0))
_CONTROL = re.compile(r"[\x00-\x08\x0e-\x1f\x7f-\x84\x86-\x9f\u202a-\u202e\u2066-\u2069]")


def _mkdir_private(directory: Path) -> None:
    """Create every missing ancestor with mode 0o700 (mkdir's mode only covers the leaf)."""
    missing = []
    current = directory
    while not current.exists():
        missing.append(current)
        if current.parent == current:
            break
        current = current.parent
    for folder in reversed(missing):
        folder.mkdir(mode=0o700, exist_ok=True)
        os.chmod(folder, 0o700)


def append_memory(event: str) -> None:
    # Resolve the home directory only when it is needed: Path.home() raises RuntimeError
    # for an account without one, which must not break an explicitly configured path.
    # A blank or padded value (a common env-file typo) must not silently log to a
    # file named "   " in the cwd: blank means unset, padding is trimmed.
    configured = (os.environ.get("HARK_MEMORY_PATH") or "").strip()
    if configured:
        path = Path(configured).expanduser()
    else:
        # An empty HOME makes Path.home() return "/" (the filesystem root), so the
        # default log would silently land in /.local/state instead of failing.
        if os.environ.get("HOME") is not None and not os.environ["HOME"].strip():
            raise RuntimeError("Could not determine home directory.")
        path = (Path.home() / ".local/state/hark-empire/memory.md").expanduser()
    _mkdir_private(path.parent)
    timestamp = datetime.now(UTC).isoformat(timespec="seconds")
    # NUL, C0/C1 terminal escapes, or bidi overrides would make the log binary to
    # grep, repaint a viewer's screen, or visually forge the entry's text.
    try:
        text = str(event)
    except Exception:  # a broken __str__ must not lose the event or crash the caller
        text = f"<{type(event).__name__} event>"
    summary = " ".join(_CONTROL.sub("", text).splitlines()).strip()
    if len(summary) > 2000:  # one runaway event must not bloat the log without bound
        summary = summary[:2000] + "…[truncated]"
    entry = f"- {timestamp} {summary}\n"

    # Keep the leading separator and entry in one append, even for legacy files
    # that end without a newline.
    with (
        _write_lock,
        open(
            path, "a+b", opener=lambda name, flags: os.open(name, flags, 0o600)
        ) as stream,
    ):
        # An existing file keeps its old mode on open; tighten it so a log created
        # with a permissive umask does not stay world-readable.
        os.chmod(path, 0o600)
        if stream.tell():
            stream.seek(-1, os.SEEK_END)
            if stream.read(1) != b"\n":
                entry = "\n" + entry
        # A lone surrogate (broken emoji from a chat API) cannot be encoded strictly;
        # losing the whole entry over one character would hide the event.
        stream.write(entry.encode("utf-8", "replace"))


def parse_memory_entry(line: str) -> tuple[datetime, str]:
    """Parse one ``append_memory`` line back into ``(timestamp, summary)``.

    Pure inverse of the line format ``- <ISO-8601 timestamp> <summary>``:
    no file or clock access, so callers can scan a memory log they have
    already read. A trailing newline is ignored and a ``Z`` suffix is
    accepted as UTC. The summary may be empty (``append_memory("")``)
    and may itself contain spaces. Raises TypeError for non-strings
    and ValueError for lines that are not in the entry format or whose
    timestamp is naive (entries are always written timezone-aware).
    """
    if not isinstance(line, str):
        raise TypeError("memory entry must be a string")
    text = line.rstrip("\r\n")
    if not text.startswith("- "):
        raise ValueError("memory entry must start with '- '")
    stamp, separator, summary = text[2:].partition(" ")
    if not separator and not stamp:
        raise ValueError("memory entry is missing its timestamp")
    try:
        timestamp = datetime.fromisoformat(stamp.replace("Z", "+00:00"))  # noqa: FURB162 - Python 3.10 cannot parse "Z"
    except ValueError:
        raise ValueError(f"invalid memory entry timestamp: {stamp!r}") from None
    if timestamp.tzinfo is None:
        raise ValueError("memory entry timestamp must be timezone-aware")
    return timestamp, summary
