import pytest
import sys
sys.path.insert(0, "scripts")
import agent_ui


def test_heading_order_verdict_none_input():
    """None 입력은 invalid=1, ok=False 반환"""
    result = agent_ui.heading_order_verdict(None)
    assert result["ok"] is False
    assert result["invalid"] == 1


def test_heading_order_verdict_bool_item_invalid():
    """bool 값은 invalid 카운트에 포함"""
    result = agent_ui.heading_order_verdict([True, False])
    assert result["invalid"] == 2


def test_heading_order_verdict_valid_single_h1_no_skips():
    """h1 하나, 스킵 없음, ok=True"""
    result = agent_ui.heading_order_verdict(["h1", "h2", "h3"])
    assert result["ok"] is True
    assert result["h1_count"] == 1
    assert result["skips"] == []
