"""Acknowledge in the caller, then run blocking or coroutine jobs off-thread."""

import asyncio
import inspect
from collections import deque
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from threading import Lock
from typing import Literal
from uuid import uuid4

from .memory import append_memory

_MAX_PENDING = 128
_HISTORY = 256
_pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="hark")
_lock = Lock()


@dataclass(frozen=True)
class JobStatus:
    state: Literal["queued", "running", "succeeded", "failed"]
    result: object = None
    error: str | None = None
    memory_error: str | None = None


_jobs: dict[str, JobStatus] = {}
_finished: deque[str] = deque()


def bg_status(job_id: str) -> JobStatus:
    """Return a snapshot or raise KeyError for unknown or expired IDs."""
    with _lock:
        return _jobs[job_id]


async def _resolve(awaitable):
    return await awaitable


def _run(job_id: str, work: Callable, label: str) -> None:
    with _lock:
        _jobs[job_id] = JobStatus("running")

    try:
        result = work()
        if inspect.isawaitable(result):
            result = asyncio.run(_resolve(result))
    except BaseException as exc:  # noqa: BLE001 - cancelled jobs must also reach a terminal state
        # An exception text or a return value can contain credentials.
        status = JobStatus("failed", error=type(exc).__name__)
    else:
        status = JobStatus("succeeded", result=result)

    try:
        append_memory(f"{label} [{job_id}] {status.state}")
    except Exception as exc:  # noqa: BLE001 - logging must never leave a job running
        status = replace(status, memory_error=type(exc).__name__)

    with _lock:
        _jobs[job_id] = status
        _finished.append(job_id)
        if len(_finished) > _HISTORY:
            del _jobs[_finished.popleft()]


def _print_reply(line: str) -> None:
    print(line, flush=True)


def bg_spawn(
    work: Callable[[], object],
    *,
    reply: Callable[[str], None] = _print_reply,
    label: str = "작업",
) -> str:
    """Deliver one synchronous reply before submitting work. Return the job ID."""
    if not callable(work):
        raise TypeError("work must be callable")
    if not isinstance(label, str):
        raise TypeError("label must be a string")
    job_id = uuid4().hex
    with _lock:
        if len(_jobs) - len(_finished) >= _MAX_PENDING:
            raise RuntimeError("background queue full")
        _jobs[job_id] = JobStatus("queued")

    try:
        response = reply(f"접수했습니다. 백그라운드에서 처리할게요. [{job_id}]")
        # A coroutine, a Future or any other awaitable means the reply never arrived.
        if inspect.isawaitable(response):
            if inspect.iscoroutine(response):
                response.close()
            raise TypeError("reply must deliver synchronously")
        _pool.submit(_run, job_id, work, label)
    except BaseException:
        with _lock:
            del _jobs[job_id]
        raise
    return job_id
