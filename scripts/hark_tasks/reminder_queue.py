"""A small in-memory queue of reminders ordered by due time.

Times are plain numbers (for example ``time.monotonic()`` values) supplied
by the caller, so the queue itself never sleeps or reads a clock.  It is
safe to push and pop from different threads.
"""

import heapq
import math
import threading


class ReminderQueue:
    """Hold at most ``capacity`` pending reminders, earliest due first."""

    def __init__(self, capacity: int = 256) -> None:
        if isinstance(capacity, bool) or not isinstance(capacity, int) or capacity < 1:
            raise ValueError("capacity must be a positive integer")
        self._capacity = capacity
        self._lock = threading.Lock()
        self._heap: list[tuple[float, int, int, str]] = []  # due, seq, id, text
        self._live: set[int] = set()
        self._seq = 0
        self._next_id = 1

    def push(self, text: str, due_at: float) -> int:
        """Queue ``text`` for ``due_at`` and return its reminder id."""
        if not isinstance(text, str) or not text.strip():
            raise ValueError("reminder text must be a non-empty string")
        if (
            isinstance(due_at, bool)
            or not isinstance(due_at, (int, float))
            or not math.isfinite(due_at)
        ):
            raise ValueError("due_at must be a finite number")
        with self._lock:
            if len(self._live) >= self._capacity:
                raise RuntimeError("reminder queue full")
            reminder_id = self._next_id
            self._next_id += 1
            heapq.heappush(self._heap, (float(due_at), self._seq, reminder_id, text))
            self._seq += 1
            self._live.add(reminder_id)
            return reminder_id

    def cancel(self, reminder_id: int) -> bool:
        """Drop a pending reminder; return False if it is not pending."""
        with self._lock:
            if reminder_id not in self._live:
                return False
            self._live.discard(reminder_id)
            # Cancelled entries below the top are otherwise kept until they come due.
            if len(self._heap) > 2 * len(self._live) + 16:
                self._heap = [item for item in self._heap if item[2] in self._live]
                heapq.heapify(self._heap)
            return True

    def peek(self) -> tuple[float, str] | None:
        """Return ``(due_at, text)`` of the earliest reminder, if any."""
        with self._lock:
            self._drop_cancelled()
            if not self._heap:
                return None
            due_at, _, _, text = self._heap[0]
            return due_at, text

    def pop_due(self, now: float) -> list[str]:
        """Remove and return texts due at or before ``now``, earliest first."""
        if (
            isinstance(now, bool)
            or not isinstance(now, (int, float))
            or not math.isfinite(now)
        ):
            raise ValueError("now must be a finite number")
        due: list[str] = []
        with self._lock:
            while True:
                self._drop_cancelled()
                if not self._heap or self._heap[0][0] > now:
                    return due
                _, _, reminder_id, text = heapq.heappop(self._heap)
                self._live.discard(reminder_id)
                due.append(text)

    def _drop_cancelled(self) -> None:
        while self._heap and self._heap[0][2] not in self._live:
            heapq.heappop(self._heap)

    def __len__(self) -> int:
        with self._lock:
            return len(self._live)
