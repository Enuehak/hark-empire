import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from email.utils import formatdate
from types import SimpleNamespace
from unittest.mock import Mock

from model_rate_limit import (
    TokenBudget,
    post_with_budget,
    request_cost,
    retry_after_seconds,
)


class RateLimitTests(unittest.TestCase):
    def setUp(self):
        self.now = 0
        self.delays = []
        self.budget = TokenBudget(1000, clock=lambda: self.now, sleep=self.sleep)

    def sleep(self, delay):
        self.delays.append(delay)
        self.now += delay

    @staticmethod
    def response(status, retry_after=None):
        return SimpleNamespace(status_code=status, headers={"Retry-After": retry_after}, close=Mock())

    def post(self, send, cost=600):
        return post_with_budget(send, self.budget, cost, sleep=self.sleep, jitter=lambda *_: 0)

    def test_budget_is_shared_across_calls(self):
        send = Mock(return_value=self.response(200))
        self.post(send)
        self.post(send)
        self.assertEqual(self.delays, [60])
        self.assertEqual(send.call_count, 2)

    def test_retry_after_and_retry_share_budget(self):
        limited, ok = self.response(429, "2"), self.response(200)
        send = Mock(side_effect=[limited, ok])
        self.assertIs(self.post(send), ok)
        self.assertEqual(self.delays, [2, 58])
        limited.close.assert_called_once()

    def test_parallel_capacity_stays_reserved_until_completion(self):
        entered = threading.Event()
        release = threading.Event()
        second = Mock(return_value=self.response(200))

        def first():
            entered.set()
            assert release.wait(3)
            return self.response(200)

        with ThreadPoolExecutor(2) as pool:
            a = pool.submit(self.post, first)
            assert entered.wait(2)
            b = pool.submit(self.post, second)
            try:
                with self.assertRaises(TimeoutError):
                    b.result(timeout=0.05)
                second.assert_not_called()
            finally:
                release.set()
            assert a.result().status_code == b.result().status_code == 200
        assert self.delays == [60] and self.budget.used == 600

    def test_unavailable_retry_keeps_budget_and_closes_previous_response(self):
        first, ok = self.response(503, "1"), self.response(200)
        assert self.post(Mock(side_effect=[first, ok]), 100) is ok
        assert self.budget.used == 200 and self.delays == [1]
        first.close.assert_called_once()

    def test_invalid_limits_and_retry_header_types(self):
        for limit in (True, float("nan"), float("inf")):
            with self.assertRaises(ValueError):
                TokenBudget(limit)
        assert retry_after_seconds(0) == 0
        for header in ([1], {"delay": 1}):
            assert retry_after_seconds(header) is None

    def test_retry_after_http_date_and_invalid(self):
        self.assertEqual(retry_after_seconds(formatdate(160, usegmt=True), now=lambda: 100), 60)
        for value in ("garbage", "NaN", "-1", None):
            self.assertIsNone(retry_after_seconds(value))

    def test_long_retry_after_returns_without_retry(self):
        limited = self.response(429, "61")
        send = Mock(return_value=limited)
        self.assertIs(self.post(send), limited)
        send.assert_called_once()
        self.assertEqual(self.delays, [])

    def test_backoff_is_bounded(self):
        replies = [self.response(429) for _ in range(3)]
        send = Mock(side_effect=replies)
        self.assertIs(self.post(send, 100), replies[-1])
        self.assertEqual(self.delays, [1, 2])
        self.assertEqual(send.call_count, 3)

    def test_request_above_budget_is_not_sent(self):
        send = Mock()
        with self.assertRaises(ValueError):
            self.post(send, 1001)
        send.assert_not_called()

    def test_estimate_includes_utf8_byte_length(self):
        self.assertEqual(request_cost([{"content": "한"}]) - request_cost([{"content": "a"}]), 2)

    # --- T8: Retry-After boundaries (0, non-numeric, 60s cap, inf) and TokenBudget exhaustion/wait ---

    def test_retry_after_zero_retries_immediately(self):
        self.assertEqual(retry_after_seconds("0"), 0.0)
        limited, ok = self.response(429, "0"), self.response(200)
        send = Mock(side_effect=[limited, ok])
        self.assertIs(self.post(send), ok)
        # sleep(0) for Retry-After, then 60s only because the shared budget is exhausted
        self.assertEqual(self.delays, [0, 60])
        limited.close.assert_called_once()

    def test_retry_after_empty_and_non_numeric_are_ignored(self):
        for value in ("", "abc", "1,5", "inf", "-inf", "1e999"):
            with self.subTest(value=value):
                self.assertIsNone(retry_after_seconds(value))

    def test_non_numeric_retry_after_falls_back_to_backoff(self):
        replies = [self.response(429, "abc") for _ in range(3)]
        send = Mock(side_effect=replies)
        self.assertIs(self.post(send, 100), replies[-1])
        self.assertEqual(self.delays, [1, 2])
        replies[0].close.assert_called_once()
        replies[1].close.assert_called_once()
        replies[2].close.assert_not_called()

    def test_retry_after_exactly_at_cap_is_retried(self):
        limited, ok = self.response(429, "60"), self.response(200)
        send = Mock(side_effect=[limited, ok])
        self.assertIs(self.post(send, 100), ok)
        self.assertEqual(self.delays, [60])

    def test_retry_after_far_above_cap_returns_without_retry(self):
        for value in ("61", "601", "86400"):
            with self.subTest(value=value):
                self.delays.clear()
                limited = self.response(429, value)
                send = Mock(return_value=limited)
                self.assertIs(self.post(send, 100), limited)
                send.assert_called_once()
                self.assertEqual(self.delays, [])
                limited.close.assert_not_called()

    def test_http_date_in_the_past_means_no_wait(self):
        self.assertEqual(retry_after_seconds(formatdate(50, usegmt=True), now=lambda: 100), 0)

    def test_http_date_far_in_the_future_returns_without_retry(self):
        limited = self.response(429, formatdate(time.time() + 3600, usegmt=True))
        send = Mock(return_value=limited)
        self.assertIs(self.post(send, 100), limited)
        send.assert_called_once()
        self.assertEqual(self.delays, [])

    def test_budget_must_be_positive(self):
        for limit in (0, -5):
            with self.subTest(limit=limit), self.assertRaises(ValueError):
                TokenBudget(limit)

    def test_request_exactly_at_limit_does_not_wait(self):
        self.budget.wait_for_capacity(1000)
        self.assertEqual(self.delays, [])

    def test_wait_ends_when_oldest_charge_expires(self):
        self.budget.charge(600)  # expires at t=60
        self.now = 30
        self.budget.charge(300)  # expires at t=90
        self.budget.wait_for_capacity(200)
        self.assertEqual(self.delays, [30])
        self.assertEqual(self.now, 60)
        self.assertEqual(self.budget.used, 300)

    def test_cost_that_would_credit_the_budget_is_rejected(self):
        for bad in (-1, -600, float("nan"), float("inf"), True, "600"):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    self.budget.charge(bad)
                with self.assertRaises(ValueError):
                    self.budget.wait_for_capacity(bad)
        self.assertEqual(self.budget.used, 0)
        self.assertEqual(list(self.budget.charges), [])

    def test_zero_cost_is_a_harmless_no_op(self):
        self.budget.charge(0)
        self.budget.wait_for_capacity(1000)
        self.assertEqual(self.budget.used, 0)
        self.assertEqual(self.delays, [])

    def test_boolean_retry_after_is_not_a_delay(self):
        for bad in (True, False):
            with self.subTest(bad=bad):
                self.assertIsNone(retry_after_seconds(bad))

    def test_failed_send_is_still_charged(self):
        send = Mock(side_effect=RuntimeError("boom"))
        with self.assertRaises(RuntimeError):
            self.post(send)
        self.assertEqual(self.budget.used, 600)
        send.assert_called_once()

    def test_budget_waits_for_oldest_charge_only(self):
        self.budget.charge(600)
        self.now = 30
        self.budget.charge(400)
        self.budget.wait_for_capacity(600)
        # 가장 오래된 차감(60초 만료)까지 30초만 기다린다
        self.assertEqual(self.delays, [30])

    def test_request_cost_many_messages_linear(self):
        one = request_cost([{"content": "abcd"}])
        many = request_cost([{"content": "abcd"}] * 10)
        self.assertEqual(many - one, 9 * (16 + 4))


# ── Jake-Worker-Fleet 자동 추가: t12-retry600 (2026-12-14T22:32:00Z)
def test_retry_after_600_returns_without_retry():
    now = [0]
    delays = []
    def fake_sleep(delay):
        delays.append(delay)
        now[0] += delay
    budget = TokenBudget(1000, clock=lambda: now[0], sleep=fake_sleep)
    limited = SimpleNamespace(status_code=429, headers={"Retry-After": "600"}, close=Mock())
    send = Mock(return_value=limited)
    result = post_with_budget(send, budget, 100, sleep=fake_sleep, jitter=lambda *_: 0)
    assert result is limited
    send.assert_called_once()
    assert delays == []
    limited.close.assert_not_called()


def test_retry_after_600_seconds_parsed_and_not_retried():
    assert retry_after_seconds("600") == 600.0
    now = [0]
    delays = []
    def fake_sleep(delay):
        delays.append(delay)
        now[0] += delay
    budget = TokenBudget(1000, clock=lambda: now[0], sleep=fake_sleep)
    limited = SimpleNamespace(status_code=429, headers={"Retry-After": "600"}, close=Mock())
    ok = SimpleNamespace(status_code=200, headers={}, close=Mock())
    send = Mock(side_effect=[limited, ok])
    result = post_with_budget(send, budget, 100, sleep=fake_sleep, jitter=lambda *_: 0)
    assert result is limited
    assert send.call_count == 1
    assert delays == []


def test_message_cost_counts_all_frames_and_only_text_bytes():
    frames = [{}, {"content": None}, {"content": 42}, {"content": ["text"]},
              {"content": False}, {"content": {}}, {"content": "한A"}]
    assert request_cost([]) == 512 + 32
    assert request_cost(iter(frames)) == 512 + 32 + 16 * len(frames) + 4


# --- T8 cycle3 w15: fractional cap, minimum limit, reservation and expiry boundaries ---

def test_fractional_retry_after_around_cap():
    assert retry_after_seconds("59.5") == 59.5
    assert retry_after_seconds("60.5") == 60.5
    for value, retried in (("59.5", True), ("60.5", False)):
        now = [0.0]
        delays = []

        def fake_sleep(delay, now=now, delays=delays):
            delays.append(delay)
            now[0] += delay

        budget = TokenBudget(1000, clock=lambda now=now: now[0], sleep=fake_sleep)
        limited = SimpleNamespace(status_code=429, headers={"Retry-After": value}, close=Mock())
        ok = SimpleNamespace(status_code=200, headers={}, close=Mock())
        send = Mock(side_effect=[limited, ok])
        result = post_with_budget(send, budget, 100, sleep=fake_sleep, jitter=lambda *_: 0)
        if retried:
            assert result is ok
            assert send.call_count == 2
            assert delays == [59.5]
            limited.close.assert_called_once()
        else:
            assert result is limited
            send.assert_called_once()
            assert delays == []
            limited.close.assert_not_called()


def test_budget_limit_one_is_the_minimum():
    for limit in (0.5, 0.999):
        try:
            TokenBudget(limit)
        except ValueError:
            pass
        else:
            raise AssertionError(f"limit {limit} should be rejected")
    budget = TokenBudget(1, clock=lambda: 0, sleep=lambda delay: None)
    budget.wait_for_capacity(1)
    try:
        budget.wait_for_capacity(1.000001)
    except ValueError:
        pass
    else:
        raise AssertionError("cost above a limit of 1 should be rejected")


def test_reserved_charge_above_reservation_is_rejected_without_mutation():
    budget = TokenBudget(1000, clock=lambda: 0, sleep=lambda delay: None)
    budget.wait_for_capacity(100, reserve=True)
    try:
        budget.charge(100.5, reserved=True)
    except ValueError:
        pass
    else:
        raise AssertionError("charge above the reservation should be rejected")
    assert budget.used == 0
    assert budget._in_flight == 100
    assert list(budget.charges) == []
    budget.charge(40, reserved=True)
    assert budget.used == 40
    assert budget._in_flight == 60
    budget.charge(60, reserved=True)
    assert budget.used == 100
    assert budget._in_flight == 0


def test_charge_expires_exactly_at_window_boundary():
    now = [0.0]
    delays = []

    def fake_sleep(delay):
        delays.append(delay)
        now[0] += delay

    budget = TokenBudget(1000, clock=lambda: now[0], sleep=fake_sleep)
    budget.charge(600)
    now[0] = 59.5
    budget.wait_for_capacity(401)
    assert delays == [0.5]
    assert now[0] == 60.0
    assert budget.used == 0
    assert list(budget.charges) == []


def test_non_retryable_status_is_returned_once_and_still_charged():
    now = [0.0]
    delays = []
    budget = TokenBudget(1000, clock=lambda: now[0], sleep=delays.append)
    failed = SimpleNamespace(status_code=500, headers={"Retry-After": "0"}, close=Mock())
    send = Mock(return_value=failed)
    result = post_with_budget(send, budget, 100, sleep=delays.append, jitter=lambda *_: 0)
    assert result is failed
    send.assert_called_once()
    assert delays == []
    assert budget.used == 100
    failed.close.assert_not_called()



# --- T8 w16: pick_fallback_model_2005 (models.py) ---

def test_pick_fallback_model_prefers_preferred_when_usable():
    from models import pick_fallback_model_2005

    assert pick_fallback_model_2005(["a", "b", "c"], preferred="c") == "c"
    assert pick_fallback_model_2005(["a", "b"], preferred=" b ") == "b"


def test_pick_fallback_model_skips_failed_and_falls_back_in_order():
    from models import pick_fallback_model_2005

    assert pick_fallback_model_2005(["a", "b", "c"], failed=["a"]) == "b"
    assert pick_fallback_model_2005(["a", "b", "c"], failed={"a", "b"}, preferred="a") == "c"
    assert pick_fallback_model_2005(["a", "b"], failed=[" a ", "b"]) is None


def test_pick_fallback_model_ignores_blanks_dupes_and_bad_types():
    from models import pick_fallback_model_2005

    assert pick_fallback_model_2005(["", "  ", None, 42, " a ", "a", "b"]) == "a"
    assert pick_fallback_model_2005([]) is None
    assert pick_fallback_model_2005(None, preferred="ghost") is None
    assert pick_fallback_model_2005(["a"], preferred="ghost") == "a"


def test_retry_after_600_spellings_all_gate_the_retry():
    for value in ("600.0", "6e2", "+600", " 600 "):
        assert retry_after_seconds(value) == 600.0
        limited = SimpleNamespace(
            status_code=503, headers={"Retry-After": value}, close=Mock())
        send = Mock(return_value=limited)
        budget = TokenBudget(1000, clock=lambda: 0, sleep=lambda delay: None)
        result = post_with_budget(
            send, budget, 100, sleep=lambda delay: None, jitter=lambda *_: 0)
        assert result is limited
        send.assert_called_once()
        limited.close.assert_not_called()


def test_retry_after_just_above_cap_gates_the_retry():
    limited = SimpleNamespace(
        status_code=429, headers={"Retry-After": "60.000001"}, close=Mock())
    send = Mock(return_value=limited)
    budget = TokenBudget(1000, clock=lambda: 0, sleep=lambda delay: None)
    result = post_with_budget(
        send, budget, 100, sleep=lambda delay: None, jitter=lambda *_: 0)
    assert result is limited
    send.assert_called_once()
