"""models.py / model_rate_limit.py 경계 테스트 (사이클3 w4).

models.py는 requests 의존이라 기존 패턴대로 AST로 헬퍼만 추출한다.
"""
import ast
import pathlib
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from model_rate_limit import (
    TokenBudget,
    post_with_budget,
    request_cost,
    retry_after_seconds,
)


def _helpers():
    src = pathlib.Path(__file__).resolve().parents[1] / "scripts" / "models.py"
    tree = ast.parse(src.read_text(encoding="utf-8"))
    nodes = [n for n in tree.body
             if (isinstance(n, ast.FunctionDef) and n.name in ("parse_models", "parse_prompts"))
             or (isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") == "DEFAULT")]
    ns = {}
    exec(compile(ast.Module(body=nodes, type_ignores=[]), str(src), "exec"), ns)  # noqa: S102 - trusted repo source
    return ns


class ParseModelsEdges(unittest.TestCase):
    def test_only_separators_and_whitespace(self):
        ns = _helpers()
        for value in (",,,", " , \t , ", "\n,\r\n,"):
            self.assertEqual(ns["parse_models"](value), [], repr(value))

    def test_dedupe_is_case_sensitive_and_keeps_first_order(self):
        ns = _helpers()
        self.assertEqual(ns["parse_models"]("B,a,b,A,a,B"), ["B", "a", "b", "A"])

    def test_internal_spaces_preserved_outer_stripped(self):
        ns = _helpers()
        self.assertEqual(
            ns["parse_models"]("  gpt 4 , gpt 4 ,gpt\t4 "),
            ["gpt 4", "gpt\t4"],
        )


class ParsePromptsEdges(unittest.TestCase):
    def test_whitespace_only_falls_back_to_copy_not_default_itself(self):
        ns = _helpers()
        got = ns["parse_prompts"]("  \n\t\n   ")
        self.assertEqual(got, ns["DEFAULT"])
        self.assertIsNot(got, ns["DEFAULT"])
        got.append("mutated")
        self.assertNotIn("mutated", ns["DEFAULT"])

    def test_crlf_and_cr_line_endings(self):
        ns = _helpers()
        self.assertEqual(ns["parse_prompts"](" one \r\n two \r three "), ["one", "two", "three"])

    def test_single_prompt_without_newline_and_none(self):
        ns = _helpers()
        self.assertEqual(ns["parse_prompts"]("  only one  "), ["only one"])
        self.assertEqual(ns["parse_prompts"](None), ns["DEFAULT"])


class RateLimitEdges(unittest.TestCase):
    def setUp(self):
        self.now = 0.0
        self.delays = []

    def sleep(self, delay):
        self.delays.append(delay)
        self.now += delay

    @staticmethod
    def response(status, retry_after=None):
        return SimpleNamespace(status_code=status, headers={"Retry-After": retry_after}, close=Mock())

    def test_minimum_budget_limit_one(self):
        budget = TokenBudget(1, clock=lambda: self.now, sleep=self.sleep)
        budget.wait_for_capacity(1)  # 정확히 한도면 대기 없음
        self.assertEqual(self.delays, [])
        with self.assertRaises(ValueError):
            budget.wait_for_capacity(2)

    def test_charge_expires_exactly_at_window_boundary(self):
        budget = TokenBudget(1000, clock=lambda: self.now, sleep=self.sleep)
        budget.charge(500)
        self.now = 10
        budget.charge(500)
        self.now = 60  # 첫 차감 만료 시각과 정확히 같으면 만료 처리
        budget.wait_for_capacity(500)
        self.assertEqual(self.delays, [])
        self.assertEqual(budget.used, 500)

    def test_request_cost_ignores_role_and_extra_keys(self):
        plain = request_cost([{"content": "hi"}])
        fancy = request_cost([{"role": "system", "content": "hi", "name": "x" * 100}])
        self.assertEqual(plain, fancy)

    def test_retry_after_signed_and_scientific_notation(self):
        self.assertEqual(retry_after_seconds("+5"), 5.0)
        self.assertEqual(retry_after_seconds("5e1"), 50.0)
        self.assertIsNone(retry_after_seconds("-0.5"))

    def test_jitter_is_added_to_fallback_backoff(self):
        budget = TokenBudget(1000, clock=lambda: self.now, sleep=self.sleep)
        replies = [self.response(429), self.response(200)]
        send = Mock(side_effect=replies)
        got = post_with_budget(send, budget, 100, sleep=self.sleep, jitter=lambda lo, hi: 0.25)
        self.assertIs(got, replies[-1])
        self.assertEqual(self.delays, [1.25])
        replies[0].close.assert_called_once()
        replies[-1].close.assert_not_called()

    def test_final_429_is_not_closed(self):
        budget = TokenBudget(10000, clock=lambda: self.now, sleep=self.sleep)
        replies = [self.response(429, "0") for _ in range(3)]
        send = Mock(side_effect=replies)
        got = post_with_budget(send, budget, 100, sleep=self.sleep, jitter=lambda *_: 0)
        self.assertIs(got, replies[-1])
        replies[0].close.assert_called_once()
        replies[1].close.assert_called_once()
        replies[2].close.assert_not_called()


if __name__ == "__main__":
    unittest.main()
