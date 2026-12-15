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

import ast
import difflib
import hashlib
import json
import logging
import os
import posixpath
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import textwrap
from contextlib import contextmanager
from pathlib import Path

MAX_FILE_BYTES = 80_000      # one file in a patch
MAX_TOTAL_BYTES = 200_000    # the whole patch
MAX_FILES = 10


def patch_digest(patch):
    """Bind the code report to the exact proposal that passed verification."""
    return hashlib.sha256(json.dumps(patch, sort_keys=True).encode()).hexdigest()


def has_test_assertion(tree):
    """Only consider assertions inside newly added test cases."""
    functions = [node for node in tree.body if isinstance(node, ast.FunctionDef)]
    for cls in tree.body:
        if isinstance(cls, ast.ClassDef) and cls.name.startswith("Test"):
            functions.extend(node for node in cls.body if isinstance(node, ast.FunctionDef))
    for test in functions:
        if not test.name.startswith("test"):
            continue
        for node in ast.walk(test):
            if isinstance(node, ast.Assert) and any(
                    isinstance(n, (ast.Name, ast.Call)) for n in ast.walk(node.test)):
                return True
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                    and node.func.attr.startswith(("assert", "raises"))):
                return True
    return False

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


# Files that steer the verification run itself: a patch that adds one can deselect the
# failing tests or replace a module the checks import, and then "passes".
_HARNESS_FILES = frozenset({"conftest.py", "sitecustomize.py", "usercustomize.py",
                            "pytest.ini", "tox.ini", "setup.cfg", "pyproject.toml"})
_SHADOWED = frozenset(sys.stdlib_module_names) | {"pytest", "_pytest", "pluggy", "ruff"}


def harness_control(path) -> str:
    """Why a path could rig the checks that judge it, or "" when it cannot."""
    if not isinstance(path, str) or not path:
        return ""
    parts = path.lower().split("/")
    name = parts[-1]
    if name in _HARNESS_FILES or name.endswith(".pth"):
        return "controls the test harness"
    if len(parts) >= 2 and parts[0] in ("scripts", "tests"):
        # scripts/ and tests/ are both on sys.path during verification.
        module = parts[1][:-3] if len(parts) == 2 and name.endswith(".py") else (
            parts[1] if len(parts) > 2 else "")
        if module in _SHADOWED:
            return "shadows an importable module"
    return ""


def run_group(cmd, *, timeout, **kwargs):
    """Captured text run whose timeout kills the whole process group, not just the parent."""
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                            errors="replace", start_new_session=True, **kwargs)
    try:
        out, err = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except (OSError, AttributeError) as group_error:
            try:
                proc.kill()
            except ProcessLookupError:
                pass  # The child exited before it could be killed.
            except OSError as kill_error:
                logging.getLogger(__name__).warning("Process cleanup failed: %s; %s", group_error, kill_error)
        try:
            proc.communicate(timeout=10)
        except subprocess.TimeoutExpired:
            logging.getLogger(__name__).warning("Timed out while draining output after stopping the command")
        except OSError as drain_error:
            logging.getLogger(__name__).warning("Could not drain output after stopping the command: %s", drain_error)
        raise
    return subprocess.CompletedProcess(cmd, proc.returncode, out, err)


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
    if len(entries) > MAX_FILES:
        return [], [f"patch exceeds the {MAX_FILES} file limit"]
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
            problems.append(f"{path}: outside the writable area")
            continue
        rigged = harness_control(path)
        if rigged:
            problems.append(f"{path}: {rigged}, off limits")
            continue
        if not isinstance(content, str) or not content.strip():
            problems.append(f"{path}: empty content")
            continue
        try:
            size = len(content.encode("utf-8"))
            path.encode("utf-8")
        except UnicodeError:
            problems.append("invalid UTF-8 in patch")
            continue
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


def edit_problems(root, entries, *, require_tests=False):
    """Compare against the actual checkout before either verification or publication."""
    base = Path(root).resolve()
    problems = []
    tested = False
    for entry in entries:
        path, content = entry["path"], entry["content"]
        target = base / path
        if resolve_within(base, path) != target or target.is_symlink():
            problems.append(f"{path}: use a regular repository path without links")
            continue
        try:
            original = ""
            if target.exists():
                original = target.read_bytes().decode("utf-8")
                old = original.splitlines()
                new = content.splitlines()
                if old == new:
                    problems.append(f"{path}: unchanged, remove this file")
                    continue
                appended = content.startswith(original) and (
                    not original or original.endswith(("\n", "\r"))
                    or content[len(original):].startswith(("\n", "\r")))
                if not appended:
                    # Bound both proportional and absolute loss. Tests may only grow.
                    kept = sum(block.size for block in
                               difflib.SequenceMatcher(None, old, new).get_matching_blocks())
                    if (path.startswith("tests/") or len(old) - kept > min(20, len(old) // 5)
                            or (old and not kept)):
                        problems.append(f"{path}: overwrite rejected, append or edit fewer lines")
                        continue
            if path.endswith(".py"):
                tree = ast.parse(content, filename=path)
                names = [n.name for n in tree.body if isinstance(
                    n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))]
                if len(set(names)) != len(names):
                    problems.append(f"{path}: duplicate definition would replace existing code")
                for node in tree.body:
                    if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        continue
                    body = node.body[1:] if ast.get_docstring(node) is not None else node.body
                    if not body or all(isinstance(stmt, ast.Pass) or
                                       (isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant))
                                       for stmt in body):
                        problems.append(f"{path}: implement {node.name} instead of a stub")
                if not any(not isinstance(node, (ast.Pass, ast.Expr)) for node in tree.body):
                    problems.append(f"{path}: provide an implementation, not a placeholder")
                if path.startswith("tests/") and target.name.startswith("test_"):
                    # Methods appended to the last test class arrive indented.
                    additions = ast.parse(textwrap.dedent(content[len(original):]))
                    if has_test_assertion(additions):
                        tested = True
                    elif require_tests:
                        problems.append(f"{path}: add a meaningful test assertion")
        except (OSError, UnicodeError, SyntaxError, ValueError, RecursionError) as exc:
            problems.append(f"{path}: {type(exc).__name__} at line {getattr(exc, 'lineno', '?')}")
    if require_tests and not tested and any(f["path"].startswith("scripts/") for f in entries):
        problems.append("include a focused offline regression test for script changes")
    return problems


@contextmanager
def verification_copy(root, entries):
    """Run each attempt in its own tree, including local edits, without Git rollback."""
    with tempfile.TemporaryDirectory(prefix="hark-check-") as temp:
        work = Path(temp) / "repo"
        shutil.copytree(root, work, symlinks=True, ignore=shutil.ignore_patterns(
            ".git", ".venv", "__pycache__", ".pytest_cache", ".ruff_cache", "out", "artifacts"))
        for entry in entries:
            target = work / entry["path"]
            if resolve_within(work, entry["path"]) != target:
                raise ValueError("invalid verification target")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(entry["content"].encode("utf-8"))
        yield work


_PYTEST_SUMMARY = re.compile(r"\b[1-9]\d* passed\b")


def _summarised(result, cmd):
    """A pytest run that exits 0 without reporting a passed test did not finish honestly."""
    if (not result["rc"] and "pytest" in cmd and isinstance(result.get("out"), str)
            and not _PYTEST_SUMMARY.search(result["out"])):
        result["rc"] = 1
        result["out"] += "\nThe test run ended without reporting any passed test."
    return result


def verify(root, entries, *, run, syntax_check, ruff, suite, suite_name):
    """Run both agents' checks against the same candidate. Never narrow a failed suite."""
    paths = [entry["path"] for entry in entries]
    results = []
    try:
        with verification_copy(root, entries) as work:
            env = {key: os.environ[key] for key in ("PATH", "LANG", "SYSTEMROOT", "TMPDIR")
                   if key in os.environ}
            env.update(REPO_ROOT=str(work), OUT_DIR=str(work / "out"), PYTHONPATH="scripts")
            options = {"cwd": work, "env": env, "isolated": True}
            results.append({"name": "syntax", **syntax_check("scripts", "tests", root=work)})
            python_paths = [p for p in paths if p.endswith(".py")]
            if python_paths:
                cmd = ruff or [sys.executable, "-m", "ruff"]
                results.append({"name": "ruff_changed", **run(
                    [*cmd, "check", *python_paths, "--output-format", "concise"],
                    **options)})
            if any(result["rc"] for result in results):
                return results
            code = [entry for entry in entries if not entry["path"].startswith("tests/")]
            if code and len(code) < len(entries):
                # A patch's own tests can mask the code they ship with (patch the module
                # at import, end the process early), so the code faces the old suite alone.
                with verification_copy(root, code) as bare:
                    alone = run(suite, **{**options, "cwd": bare, "env": {
                        **env, "REPO_ROOT": str(bare), "OUT_DIR": str(bare / "out")}},
                                timeout=900)
                if alone["rc"]:
                    alone["out"] += "\nThe existing tests must pass without the patch's tests."
                    results.append({"name": "existing_tests", **alone})
                    return results
            results.append({"name": suite_name, **run(suite, **options, timeout=900)})
            tests = [p for p in python_paths if p.startswith("tests/")
                     and Path(p).name.startswith("test_")]
            if tests and not results[-1]["rc"]:
                focused = run(
                    [sys.executable, "-m", "pytest", "-q", *tests, "-p", "no:cacheprovider"],
                    **options)
                if not focused["rc"] and re.search(
                        r"\b[1-9]\d* (skipped|xfailed|xpassed|deselected)\b", focused["out"]):
                    focused["rc"] = 1
                    focused["out"] += "\nChanged tests must run and pass without skips or xfails."
                results.append(_summarised({"name": "patch_tests", **focused}, ["pytest"]))
    except (OSError, ValueError, RuntimeError) as exc:
        results.append({"name": "verification", "rc": 1, "out": str(exc)})
    return results
