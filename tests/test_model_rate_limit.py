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


# ── Jake-Worker-Fleet 자동 추가: t8-retry (2026-12-14T14:55:06Z)
def test_retry_after_seconds_parses_numeric_values():
    assert retry_after_seconds("0") == 0.0
    assert retry_after_seconds("2.5") == 2.5
    assert retry_after_seconds(" 3.5 ") == 3.5


def test_retry_after_seconds_parses_http_date_as_utc():
    assert retry_after_seconds(
        "Thu, 01 Jan 1970 00:01:00",
        now=lambda: 0,
    ) == 60.0


def test_retry_after_seconds_respects_http_date_timezone():
    assert retry_after_seconds(
        "Thu, 01 Jan 1970 01:01:00 +0100",
        now=lambda: 0,
    ) == 60.0


def test_retry_after_seconds_clamps_past_dates_to_zero():
    assert retry_after_seconds(
        "Thu, 01 Jan 1970 00:00:00",
        now=lambda: 120,
    ) == 0.0


def test_retry_after_seconds_rejects_invalid_values():
    for value in (None, "", "garbage", "NaN", "Infinity", "-1"):
        assert retry_after_seconds(value) is None


# ── Jake-Worker-Fleet 자동 추가: t8-cost (2026-12-14T19:36:19Z)
def test_request_cost_basic():
    """기본적인 request_cost 계산 테스트"""
    from model_rate_limit import request_cost
    
    # 빈 메시지 리스트는 0 또는 최소 비용
    assert request_cost([]) >= 0
    
    # 콘텐츠가 있는 메시지 테스트
    messages = [{"content": "hello"}]
    cost = request_cost(messages)
    assert cost > 0


def test_request_cost_utf8_byte_difference():
    """UTF-8 인코딩 바이트 길이 차이 테스트"""
    from model_rate_limit import request_cost
    
    # 한글과 영문자의 바이트 길이 차이 검증
    cost_korean = request_cost([{"content": "한"}])
    cost_english = request_cost([{"content": "a"}])
    
    # 한글은 영문자보다 바이트가 길어야 함 (한글은 보통 3바이트, 영문자는 1바이트)
    assert cost_korean > cost_english
    # 차이가 2바이트가 되어야 함 (규칙에 따라 16+바이트 차이 예상)
    assert cost_korean - cost_english == 2
