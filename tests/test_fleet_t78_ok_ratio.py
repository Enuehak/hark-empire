import agent_aggregate
import pytest


def test_ok_ratio_empty_or_none():
    """빈 입력이나 None이 주어지면 0.0을 반환한다."""
    assert agent_aggregate.ok_ratio(None) == 0.0
    assert agent_aggregate.ok_ratio([]) == 0.0


def test_ok_ratio_non_dict_ignored():
    """딕셔너리가 아닌 항목은 무시하고 계산한다."""
    records = [None, "string", 123, {"ok": True}, {"ok": False}]
    assert agent_aggregate.ok_ratio(records) == 0.5


def test_ok_ratio_all_valid():
    """모든 딕셔너리 레코드의 ok 값 비율을 정확히 계산한다."""
    records = [{"ok": True}, {"ok": True}, {"ok": False}]
    assert agent_aggregate.ok_ratio(records) == pytest.approx(2 / 3)
