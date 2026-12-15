import pytest
import agent_aggregate

def test_빈_입력은_0을_반환한다():
    """빈 리스트와 None 입력은 0.0을 반환한다."""
    assert agent_aggregate.shard_success_rate([]) == 0.0
    assert agent_aggregate.shard_success_rate(None) == 0.0

def test_성공_비율을_계산한다():
    """ok가 참인 레코드 비율을 float로 반환한다."""
    records = [{"ok": True}, {"ok": False}, {"ok": True}, {}]
    assert agent_aggregate.shard_success_rate(records) == 0.5
    assert agent_aggregate.shard_success_rate([{"ok": True}]) == 1.0
    assert agent_aggregate.shard_success_rate([{"ok": False}]) == 0.0

def test_딕트가_아닌_항목은_무시한다():
    """dict가 아닌 항목은 무시하고 dict만으로 비율을 계산한다."""
    records = [{"ok": True}, "bad", None, 123, {"ok": False}]
    assert agent_aggregate.shard_success_rate(records) == 0.5
    assert agent_aggregate.shard_success_rate(["bad", None, 123]) == 0.0
