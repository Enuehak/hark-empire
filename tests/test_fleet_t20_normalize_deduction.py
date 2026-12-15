import pytest
import agent_audit


def test_normalize_deduction_returns_default_values_for_none_input():
    """None 입력 시 빈 문자열로 초기화된 dict 반환"""
    result = agent_audit.normalize_deduction(None)
    assert result == {"item": "", "why": "", "fix": ""}


def test_normalize_deduction_truncates_long_strings():
    """긴 문자열은 각각 80자, 160자로 자릅니다."""
    long_item = "a" * 100
    long_why = "b" * 200
    long_fix = "c" * 300
    result = agent_audit.normalize_deduction({"item": long_item, "why": long_why, "fix": long_fix})
    assert result["item"] == "a" * 80
    assert result["why"] == "b" * 160
    assert result["fix"] == "c" * 160


def test_normalize_deduction_strips_and_preserves_content():
    """앞뒤 공백은 strip하고 실제 내용은 유지합니다."""
    result = agent_audit.normalize_deduction({"item": "  test_item  ", "why": "  reason  ", "fix": "  solution  "})
    assert result["item"] == "test_item"
    assert result["why"] == "reason"
    assert result["fix"] == "solution"
