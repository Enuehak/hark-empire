"""Append one timestamped Markdown entry per event, outside the checkout by default."""

import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from threading import Lock

_write_lock = Lock()
UTC = timezone(timedelta(0))


def append_memory(event: str) -> None:
    default = Path.home() / ".local/state/hark-empire/memory.md"
    path = Path(os.environ.get("HARK_MEMORY_PATH") or default).expanduser()
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    timestamp = datetime.now(UTC).isoformat(timespec="seconds")
    summary = " ".join(event.splitlines()).strip()
    entry = f"- {timestamp} {summary}\n"

    # Keep the leading separator and entry in one append, even for legacy files
    # that end without a newline.
    with (
        _write_lock,
        open(
            path, "a+b", opener=lambda name, flags: os.open(name, flags, 0o600)
        ) as stream,
    ):
        if stream.tell():
            stream.seek(-1, os.SEEK_END)
            if stream.read(1) != b"\n":
                entry = "\n" + entry
        stream.write(entry.encode("utf-8"))
