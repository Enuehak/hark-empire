#!/usr/bin/env python3
"""Patch path guard shared by the code agent and the aggregate re-validation.

An AI proposes `{"path": ..., "content": ...}` entries. Before any of that text reaches
the worktree, two questions have to be answered deterministically:

  1. Is the path a plain repo-relative path? (`scripts/../../.github/workflows/x.yml`
     starts with `scripts/` and would pass a prefix check, but it is not inside the repo.)
  2. Does the resolved path still sit inside the checkout? (normalisation and the
     filesystem can disagree, so the resolved target is checked as well.)

Only then do the allowlists in `agent_code.gate_patch()` / `agent_aggregate.validate_patch()`
decide whether the location is writable at all. Keeping both answers here means the two
gates cannot drift apart.

No side effects on import: the callers own the worktree.
"""
from __future__ import annotations

import posixpath
import re
from pathlib import Path

MAX_FILE_BYTES = 80_000      # one file in a patch
MAX_TOTAL_BYTES = 200_000    # the whole patch

# NUL and other control characters never belong in a repository path.
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
_DRIVE = re.compile(r"^[A-Za-z]:")


def normalize_repo_path(raw) -> str | None:
    """Return a clean repo-relative POSIX path, or None when the value cannot be trusted.

    Rejected: non-strings, empty values, absolute paths, Windows drive letters,
    backslash separators, parent traversal (`..`), and control characters.
    """
    if not isinstance(raw, str):
        return None
    text = raw.strip()
    if not text or _CONTROL.search(text):
        return None
    if "\\" in text:                       # Windows separators hide traversal on POSIX
        return None
    if text.startswith("/") or _DRIVE.match(text):
        return None
    parts = [part for part in text.split("/") if part not in ("", ".")]
    if not parts or any(part == ".." for part in parts):
        return None
    path = posixpath.normpath("/".join(parts))
    if not path or path in (".", "..") or path.startswith("../"):
        return None
    return path


def _as_tuple(value) -> tuple:
    """`value` as a tuple of strings, whatever the caller passed."""
    if isinstance(value, str):
        return (value,)
    try:
        return tuple(str(item) for item in value)
    except TypeError:
        return ()


def is_allowed(path: str, prefixes=(), files=()) -> bool:
    """True when `path` is one of `files` or starts with one of `prefixes`."""
    if not isinstance(path, str) or not path:
        return False
    return path in _as_tuple(files) or any(path.startswith(prefix)
                                           for prefix in _as_tuple(prefixes))


def resolve_within(root, path: str) -> Path | None:
    """Resolve `path` under `root`; None when the result would leave `root`."""
    if not isinstance(path, str) or not path:
        return None
    base = Path(root).resolve()
    try:
        target = (base / path).resolve()
    except (OSError, RuntimeError):        # symlink loop, permission problem, bad name
        return None
    try:
        target.relative_to(base)
    except ValueError:
        return None
    return target


def check_files(entries, *, prefixes=(), files=(), max_file=MAX_FILE_BYTES,
                max_total=MAX_TOTAL_BYTES, secret_patterns=()):
    """Gate a patch's file list. Returns (accepted, problems).

    `accepted` holds `{"path", "content"}` with normalised paths, in input order and
    without duplicates. `problems` is a list of short human-readable reasons; the caller
    decides whether a single problem rejects the whole patch (both gates do).
    """
    accepted: list[dict] = []
    problems: list[str] = []
    seen: set[str] = set()
    if not isinstance(entries, list):
        return [], ["patch files are not a list"]
    total = 0
    for item in entries:
        if not isinstance(item, dict):
            problems.append("file entry is not an object")
            continue
        path = normalize_repo_path(item.get("path"))
        content = item.get("content")
        if path is None:
            problems.append(f"{str(item.get('path'))[:60]!r}: unusable path")
            continue
        if not is_allowed(path, prefixes, files):
            problems.append(f"{path} is outside the writable area")
            continue
        if not isinstance(content, str) or not content.strip():
            problems.append(f"{path}: empty content")
            continue
        size = len(content.encode("utf-8"))
        if size > max_file:
            problems.append(f"{path}: {size} bytes, over the {max_file // 1000}KB limit")
            continue
        total += size
        if total > max_total:
            problems.append(f"patch is {total} bytes, over the {max_total // 1000}KB cap")
            break
        hit = next((pattern for pattern in secret_patterns if re.search(pattern, content)), "")
        if hit:
            problems.append(f"{path}: looks like it contains a secret ({hit[:24]})")
            continue
        if path in seen:
            problems.append(f"{path}: duplicated in the same patch")
            continue
        seen.add(path)
        accepted.append({"path": path, "content": content})
    return accepted, problems
