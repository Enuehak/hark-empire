"""In-process rolling token budget and bounded retries for model evaluation."""
from collections import deque
from datetime import timezone
from email.utils import parsedate_to_datetime
from math import isfinite
import random
import time

WINDOW_SECONDS = 60
MAX_RETRIES = 2
MAX_RETRY_DELAY = 60
MAX_COMPLETION_TOKENS = 512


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
        if tokens_per_minute < 1:
            raise ValueError("MODEL_TPM must be positive")
        self.limit = tokens_per_minute
        self.clock = clock
        self.sleep = sleep
        self.charges = deque()
        self.used = 0

    def wait_for_capacity(self, tokens):
        tokens = _checked_tokens(tokens)
        if tokens > self.limit:
            raise ValueError(f"Estimated request cost ({tokens}) exceeds MODEL_TPM ({self.limit})")
        while True:
            now = self.clock()
            while self.charges and self.charges[0][0] <= now:
                _, expired = self.charges.popleft()
                self.used -= expired
            if self.used + tokens <= self.limit:
                return
            self.sleep(self.charges[0][0] - now)

    def charge(self, tokens):
        # Charge every attempt from completion, even on errors. This budget has one caller.
        # A negative charge would credit the window and let later requests skip the wait.
        tokens = _checked_tokens(tokens)
        self.charges.append((self.clock() + WINDOW_SECONDS, tokens))
        self.used += tokens


def request_cost(messages):
    # UTF-8 bytes plus framing and completion allowance. An estimate, not provider tokenization.
    return MAX_COMPLETION_TOKENS + 32 + sum(16 + len(m["content"].encode("utf-8")) for m in messages)


def retry_after_seconds(value, *, now=time.time):
    if not value or isinstance(value, bool):
        return None
    try:
        delay = float(value)
        return delay if isfinite(delay) and delay >= 0 else None
    except ValueError:
        try:
            when = parsedate_to_datetime(value)
            if when.tzinfo is None:
                when = when.replace(tzinfo=timezone.utc)
            return max(0.0, when.timestamp() - now())
        except (ValueError, TypeError, OverflowError, OSError):
            return None


def post_with_budget(send, budget, tokens, *, sleep=time.sleep, jitter=random.uniform):
    for attempt in range(MAX_RETRIES + 1):
        budget.wait_for_capacity(tokens)
        try:
            response = send()
        finally:
            budget.charge(tokens)
        if response.status_code != 429 or attempt == MAX_RETRIES:
            return response
        delay = retry_after_seconds(response.headers.get("Retry-After"))
        if delay is None:
            delay = 2 ** attempt + jitter(0, 0.5)
        elif delay > MAX_RETRY_DELAY:
            # Do not retry sooner than the provider asked.
            return response
        response.close()
        sleep(delay)


def budget_headroom(limit, used):
    """Tokens still chargeable in the current window; never negative.

    Pure helper for callers deciding whether a request fits before
    waiting: validates both inputs like charges, so bools/NaN/negatives
    raise ValueError instead of silently reporting spare capacity.
    """
    limit = _checked_tokens(limit)
    used = _checked_tokens(used)
    if limit < 1:
        raise ValueError("MODEL_TPM must be positive")
    return max(0, limit - used)
