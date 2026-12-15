import pytest
import agent_ui

def test_정상_입력_점수계산():
    """모든 체크가 통과하고 유효한 점수일 때 정확한 결과를 반환한다."""
    checks = [
        {"points": 10, "ok": True},
        {"points": 20, "ok": True},
        {"points": 15, "ok": False}
    ]
    result = agent_ui.summarize_checks(checks)
    assert result["earned"] == 30
    assert result["possible"] == 45
    assert result["score"] == 67  # 30/45 = 0.666... → 67 (반올림)
    assert result["failed"] == 1
    assert result["total"] == 3

def test_손상된_입력_무시():
    """비 dict 타입이나 유효하지 않은 점수는 무시하고 정상 처리한다."""
    checks = [
        "invalid",
        {"points": "not_a_number", "ok": True},
        {"points": -5, "ok": True},
        {"points": float('inf'), "ok": True},
        {"points": 10, "ok": True}
    ]
    result = agent_ui.summarize_checks(checks)
    assert result["earned"] == 10
    assert result["possible"] == 10
    assert result["score"] == 100
    assert result["failed"] == 0
    assert result["total"] == 4  # 유효하지 않은 항목 4개 무시됨

def test_빈_입력_예외처리():
    """None 또는 빈 리스트가 주어지면 기본값을 반환한다."""
    result_none = agent_ui.summarize_checks(None)
    assert result_none["earned"] == 0
    assert result_none["possible"] == 0
    assert result_none["score"] == 0
    assert result_none["failed"] == 0
    assert result_none["total"] == 0

    result_empty = agent_ui.summarize_checks([])
    assert result_empty["earned"] == 0
    assert result_empty["possible"] == 0
    assert result_empty["score"] == 0
    assert result_empty["failed"] == 0
    assert result_empty["total"] == 0
