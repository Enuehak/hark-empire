"""Acknowledge in the caller, then run blocking or coroutine jobs off-thread.

A job spawned with ``steerable=True`` receives an :class:`Inbox`. While it runs the
caller can keep sending it instructions with :func:`bg_steer`; the job reads them
between its own steps with ``inbox.take()`` (or blocks for one with ``inbox.wait()``).
"""

import asyncio
import inspect
from collections import deque
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from threading import Condition, Lock
from typing import Literal
from uuid import uuid4

from .memory import append_memory

_MAX_PENDING = 128
_HISTORY = 256
_MAX_INSTRUCTIONS = 32
_MAX_INSTRUCTION_CHARS = 4000
_pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="hark")
_lock = Lock()


@dataclass(frozen=True)
class JobStatus:
    state: Literal["queued", "running", "succeeded", "failed"]
    result: object = None
    error: str | None = None
    memory_error: str | None = None
    instructions: int = 0  # mid-task instructions accepted for this job
    unread_instructions: int = 0  # still unread when the job finished


class InboxClosed(RuntimeError):
    """The job has finished, so a new instruction can no longer reach it."""


class Inbox:
    """Instructions sent to one running job, read by the job between its steps."""

    def __init__(self, limit: int = _MAX_INSTRUCTIONS) -> None:
        self._items: deque[str] = deque()
        self._cond = Condition()
        self._closed = False
        self._limit = limit

    def put(self, text: str) -> int:
        """Queue one instruction and return how many are now waiting."""
        with self._cond:
            if self._closed:
                raise InboxClosed("job already finished")
            if len(self._items) >= self._limit:
                raise RuntimeError("instruction queue full")
            self._items.append(text)
            self._cond.notify_all()
            return len(self._items)

    def take(self) -> list[str]:
        """Return every waiting instruction, oldest first, without blocking."""
        with self._cond:
            items = list(self._items)
            self._items.clear()
            return items

    def wait(self, timeout: float | None = None) -> list[str]:
        """Block until at least one instruction arrives (or the timeout passes)."""
        with self._cond:
            self._cond.wait_for(lambda: self._items or self._closed, timeout)
        return self.take()

    def close(self) -> int:
        """Refuse further instructions and return how many were never read."""
        with self._cond:
            self._closed = True
            self._cond.notify_all()
            return len(self._items)

    def __len__(self) -> int:
        with self._cond:
            return len(self._items)


_jobs: dict[str, JobStatus] = {}
_inboxes: dict[str, Inbox] = {}
_finished: deque[str] = deque()


def bg_status(job_id: str) -> JobStatus:
    """Return a snapshot or raise KeyError for unknown or expired IDs."""
    with _lock:
        return _jobs[job_id]


async def _resolve(awaitable):
    return await awaitable


def _run(job_id: str, work: Callable, label: str, inbox: Inbox | None = None) -> None:
    with _lock:
        _jobs[job_id] = replace(_jobs[job_id], state="running")

    try:
        result = work(inbox) if inbox is not None else work()
        if inspect.isawaitable(result):
            result = asyncio.run(_resolve(result))
    except BaseException as exc:  # noqa: BLE001 - cancelled jobs must also reach a terminal state
        # An exception text or a return value can contain credentials.
        status = JobStatus("failed", error=type(exc).__name__)
    else:
        status = JobStatus("succeeded", result=result)

    unread = inbox.close() if inbox is not None else 0
    with _lock:
        status = replace(status, instructions=_jobs[job_id].instructions,
                         unread_instructions=unread)

    try:
        append_memory(f"{label} [{job_id}] {status.state}")
    except Exception as exc:  # noqa: BLE001 - logging must never leave a job running
        status = replace(status, memory_error=type(exc).__name__)

    with _lock:
        _jobs[job_id] = status
        _inboxes.pop(job_id, None)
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
    steerable: bool = False,
) -> str:
    """Deliver one synchronous reply before submitting work. Return the job ID.

    With ``steerable=True`` the work is called as ``work(inbox)`` and accepts
    instructions from :func:`bg_steer` while it is queued or running.
    """
    if not callable(work):
        raise TypeError("work must be callable")
    if not isinstance(label, str):
        raise TypeError("label must be a string")
    job_id = uuid4().hex
    with _lock:
        if len(_jobs) - len(_finished) >= _MAX_PENDING:
            raise RuntimeError("background queue full")
        _jobs[job_id] = JobStatus("queued")
        inbox = Inbox() if steerable else None
        if inbox is not None:
            _inboxes[job_id] = inbox

    try:
        response = reply(f"접수했습니다. 백그라운드에서 처리할게요. [{job_id}]")
        # A coroutine, a Future or any other awaitable means the reply never arrived.
        if inspect.isawaitable(response):
            if inspect.iscoroutine(response):
                response.close()
            raise TypeError("reply must deliver synchronously")
        _pool.submit(_run, job_id, work, label, inbox)
    except BaseException:
        with _lock:
            del _jobs[job_id]
            _inboxes.pop(job_id, None)
        raise
    return job_id


def bg_steer(job_id: str, text: str, *, reply: Callable[[str], None] | None = None) -> int:
    """Send one more instruction to a queued or running steerable job.

    Returns how many instructions are waiting for the job. Raises KeyError for an
    unknown job, InboxClosed once it has finished, ValueError for an empty, overlong
    or non-steerable request and RuntimeError when the job's queue is full.
    """
    if not isinstance(text, str) or not text.strip():
        raise ValueError("instruction must be non-empty text")
    text = text.strip()
    if len(text) > _MAX_INSTRUCTION_CHARS:
        raise ValueError(f"instruction longer than {_MAX_INSTRUCTION_CHARS} characters")
    with _lock:
        status = _jobs[job_id]
        inbox = _inboxes.get(job_id)
        if inbox is None:
            if status.state in ("succeeded", "failed"):
                raise InboxClosed("job already finished")
            raise ValueError("job does not take instructions")
        waiting = inbox.put(text)
        _jobs[job_id] = replace(status, instructions=status.instructions + 1)
    if reply is not None:
        reply(f"추가 지시를 받았어요. 다음 단계에서 반영할게요. [{job_id}]")
    try:
        append_memory(f"추가 지시 [{job_id}]")  # never the text itself: it may be private
    except Exception:  # noqa: BLE001,S110 - the instruction is already queued
        pass
    return waiting
