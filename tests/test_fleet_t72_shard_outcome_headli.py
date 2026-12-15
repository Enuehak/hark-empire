import pytest
import agent_aggregate


def test_shard_outcome_headline_invalid_inputs():
    """비정상 입력값(None, dict, str, int 등)에 대해 빈 집계 headline을 반환하는지 검증한다."""
    expected = {"total": 0, "ok": 0, "failed": 0, "unknown": 0, "pass_rate": 0.0}
    assert agent_aggregate.shard_outcome_headline(None) == expected
    assert agent_aggregate.shard_outcome_headline({"ok": True}) == expected
    assert agent_aggregate.shard_outcome_headline("not-a-list") == expected
    assert agent_aggregate.shard_outcome_headline(123) == expected


def test_shard_outcome_headline_malformed_and_unknown_rows():
    """비정상 행 및 'ok'가 불리언이 아닌 행을 unknown으로 집계하는지 검증한다."""
    records = [
        {"ok": True},
        {"ok": False},
        {"ok": "yes"},
        "not-a-dict",
        {"ok": None},
    ]
    result = agent_aggregate.shard_outcome_headline(records)
    assert result["total"] == 5
    assert result["ok"] == 1
    assert result["failed"] == 1
    assert result["unknown"] == 3
    assert result["pass_rate"] == 1.0 / 5.0


def test_shard_outcome_headline_pure_tuples_and_empty():
    """빈 리스트/튜플 입력 시 pass_rate가 0.0이고 튜플도 정상 집계하는지 검증한다."""
    assert agent_aggregate.shard_outcome_headline([]) == {
        "total": 0,
        "ok": 0,
        "failed": 0,
        "unknown": 0,
        "pass_rate": 0.0,
    }
    records_tuple = ({"ok": True}, {"ok": True}, {"ok": False})
    result = agent_aggregate.shard_outcome_headline(records_tuple)
    assert result["total"] == 3
    assert result["ok"] == 2
    assert result["failed"] == 1
    assert result["unknown"] == 0
    assert result["pass_rate"] == 2.0 / 3.0
