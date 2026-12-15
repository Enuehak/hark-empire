"""In-process rolling token budget and bounded retries for model evaluation."""
import random
import time
from collections import deque
from datetime import timedelta, timezone
from email.utils import parsedate_to_datetime
from math import isfinite
from threading import Condition

WINDOW_SECONDS = 60
UTC = timezone(timedelta(0))
MAX_RETRIES = 2
MAX_RETRY_DELAY = 60
MAX_COMPLETION_TOKENS = 512
NON_TEXT_PART_TOKENS = 1024  # flat allowance for an image or other non-text part


def _checked_tokens(tokens):
    """Reject costs that would corrupt the budget: bools, NaN/inf, negatives, non-numbers."""
    if (
        isinstance(tokens, bool)
        or not isinstance(tokens, (int, float))
        or not isfinite(tokens)
        or tokens < 0
    ):
        raise ValueError(f"tokens must be a finite, non-negative number (got {tokens!r})")
    return tokens


class TokenBudget:
    def __init__(self, tokens_per_minute, *, clock=time.monotonic, sleep=time.sleep):
        if _checked_tokens(tokens_per_minute) < 1:
            raise ValueError("MODEL_TPM must be positive")
        self.limit = tokens_per_minute
        self.clock = clock
        self.sleep = sleep
        self.charges = deque()
        self.used = 0
        self._condition = Condition()
        self._in_flight = 0

    def wait_for_capacity(self, tokens, *, reserve=False):
        tokens = _checked_tokens(tokens)
        if tokens > self.limit:
            raise ValueError(f"Estimated request cost ({tokens}) exceeds MODEL_TPM ({self.limit})")
        while True:
            with self._condition:
                now = self.clock()
                while self.charges and self.charges[0][0] <= now:
                    _, expired = self.charges.popleft()
                    self.used -= expired
                if self.used + self._in_flight + tokens <= self.limit:
                    if reserve:
                        self._in_flight += tokens
                    return
                if not self.charges:
                    self._condition.wait()
                    continue
                delay = self.charges[0][0] - now
            self.sleep(delay)

    def charge(self, tokens, *, reserved=False):
        # Transfer the reservation into a full window from completion, including errors.
        # A negative charge would credit the window and let later requests skip the wait.
        tokens = _checked_tokens(tokens)
        with self._condition:
            if reserved:
                if tokens > self._in_flight:
                    raise ValueError("charge exceeds the reservation")
                self._in_flight -= tokens
            self.charges.append((self.clock() + WINDOW_SECONDS, tokens))
            self.used += tokens
            self._condition.notify_all()


def request_cost(messages):
    # UTF-8 bytes plus framing and completion allowance. An estimate, not provider tokenization.
    cost = MAX_COMPLETION_TOKENS + 32
    for message in messages or ():
        content = message.get("content") if isinstance(message, dict) else message
        cost += 16
        if isinstance(content, str):
            cost += len(content.encode("utf-8", "replace"))
        elif isinstance(content, (list, tuple)):
            # Vision/tool messages carry a list of parts; ignoring it undercounts the request.
            for part in content:
                if not isinstance(part, dict):
                    continue
                text = part.get("text")
                if isinstance(text, str):
                    cost += len(text.encode("utf-8", "replace"))
                elif part.get("type") not in (None, "text"):
                    cost += NON_TEXT_PART_TOKENS
    return cost


def retry_after_seconds(value, *, now=time.time):
    if isinstance(value, bool) or not isinstance(value, (str, float, int)):
        return None
    try:
        delay = float(value)
        return delay if isfinite(delay) and delay >= 0 else None
    except (ValueError, OverflowError):
        try:
            when = parsedate_to_datetime(value)
            if when.tzinfo is None:
                when = when.replace(tzinfo=UTC)
            return max(0.0, when.timestamp() - now())
        except (ValueError, TypeError, OverflowError, OSError, AttributeError):
            return None


def post_with_budget(send, budget, tokens, *, sleep=time.sleep, jitter=random.uniform):
    for attempt in range(MAX_RETRIES + 1):
        budget.wait_for_capacity(tokens, reserve=True)
        try:
            response = send()
        finally:
            budget.charge(tokens, reserved=True)
        if response.status_code not in (429, 503) or attempt == MAX_RETRIES:
            return response
        delay = retry_after_seconds(response.headers.get("Retry-After"))
        if delay is None:
            delay = 2 ** attempt + jitter(0, 0.5)
        elif delay > MAX_RETRY_DELAY:
            # Do not retry sooner than the provider asked.
            return response
        response.close()
        sleep(delay)


def remaining_capacity(limit, used, in_flight=0):
    """Tokens still available under ``limit`` after ``used`` and ``in_flight``.

    Pure helper: validates inputs like the budget itself (bools, NaN/inf,
    negatives and non-numbers raise ``ValueError``) and never returns a
    negative value, so callers can compare a request cost against it
    directly without re-deriving the floor-at-zero rule.
    """
    limit = _checked_tokens(limit)
    used = _checked_tokens(used)
    in_flight = _checked_tokens(in_flight)
    return max(0, limit - used - in_flight)


def capacity_headroom_ratio(limit, used, in_flight=0):
    """Fraction of ``limit`` still free after ``used`` and ``in_flight``.

    Pure helper returning a float in ``[0.0, 1.0]``: ``1.0`` when nothing
    is consumed, ``0.0`` when the budget is full, over-committed, or the
    limit itself is zero. Inputs are validated like the budget itself
    (bools, NaN/inf, negatives and non-numbers raise ``ValueError``), so
    callers can gate or log on headroom without re-deriving the clamping.
    """
    limit = _checked_tokens(limit)
    used = _checked_tokens(used)
    in_flight = _checked_tokens(in_flight)
    if limit == 0:
        return 0.0
    return min(1.0, max(0.0, (limit - used - in_flight) / limit))
