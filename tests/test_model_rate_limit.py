import time
import unittest
from email.utils import formatdate
from types import SimpleNamespace
from unittest.mock import Mock

from model_rate_limit import TokenBudget, post_with_budget, request_cost, retry_after_seconds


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
            with self.subTest(limit=limit):
                with self.assertRaises(ValueError):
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

    def test_failed_send_is_still_charged(self):
        send = Mock(side_effect=RuntimeError("boom"))
        with self.assertRaises(RuntimeError):
            self.post(send)
        self.assertEqual(self.budget.used, 600)
        send.assert_called_once()

    # --- T10: request_cost() with None / missing / non-string content ---

    def test_request_cost_none_content_is_zero_bytes(self):
        self.assertEqual(request_cost([{"content": None}]), 512 + 32 + 16)

    def test_request_cost_missing_content_key_counts_only_the_frame(self):
        self.assertEqual(request_cost([{}]), 512 + 32 + 16)

    def test_request_cost_non_string_content_is_zero_bytes(self):
        for content in (123, 1.5, True, ["a"], {"text": "a"}, b"abc"):
            with self.subTest(content=content):
                self.assertEqual(request_cost([{"content": content}]), 512 + 32 + 16)

    def test_request_cost_empty_and_none_messages(self):
        self.assertEqual(request_cost([]), 512 + 32)
        self.assertEqual(request_cost(None), 512 + 32)

    def test_request_cost_ignores_non_dict_messages(self):
        messages = ["plain text", None, 3, {"content": "a"}]
        self.assertEqual(request_cost(messages), 512 + 32 + 16 + 1)

    def test_request_cost_mixed_messages_adds_utf8_bytes_only_for_strings(self):
        messages = [{"content": "한글"}, {"content": None}, {}, {"content": 5}]
        self.assertEqual(request_cost(messages), 512 + 32 + 16 + 6 + 16 + 16 + 16)

    def test_request_cost_frame_and_constants_are_pinned(self):
        self.assertEqual(request_cost([{"content": "a"}]) - request_cost([]), 16 + 1)
        self.assertEqual(request_cost([]), 512 + 32)

    def test_request_cost_does_not_change_the_messages_list(self):
        messages = [{"content": "hi"}, {"content": None}]
        before = [dict(m) for m in messages]
        request_cost(messages)
        self.assertEqual(messages, before)
