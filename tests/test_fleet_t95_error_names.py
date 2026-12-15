import pytest
import sys
sys.path.insert(0, "scripts")
import agent_aggregate


def test_error_names_skip_non_dict():
    """비 dict 레코드는 건너뜀"""
    assert agent_aggregate.error_names([1, "a", {"ok": True}]) == []


def test_error_names_skip_missing_name():
    """이름 없이는 추가하지 않음"""
    assert agent_aggregate.error_names([{"ok": False}]) == []


def test_error_names_dedup_and_order():
    """중복 제거 및 순서 보존"""
    recs = [
        {"ok": False, "name": "alpha"},
        {"ok": False, "name": "beta"},
        {"ok": False, "name": "alpha"},
    ]
    assert agent_aggregate.error_names(recs) == ["alpha", "beta"]
