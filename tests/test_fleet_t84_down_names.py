import pytest
import agent_aggregate


def test_down_names_returns_empty_list_for_none():
    """None 입력은 빈 목록을 반환한다."""
    assert agent_aggregate.down_names(None) == []


def test_down_names_returns_empty_list_for_non_iterable():
    """반복할 수 없는 입력은 빈 목록을 반환한다."""
    assert agent_aggregate.down_names(123) == []


def test_down_names_skips_malformed_and_successful_records():
    """정상 및 형태가 잘못된 기록은 실패 이름 목록에서 제외한다."""
    records = [
        {"ok": True, "name": "healthy"},
        {"ok": False, "name": "failed"},
        "malformed",
        None,
        {"ok": False},
        {"ok": False, "name": ""},
        {"ok": False, "name": "   "},
        {"ok": False, "name": 123},
    ]

    assert agent_aggregate.down_names(records) == ["failed"]


def test_down_names_deduplicates_preserving_first_seen_order():
    """중복된 실패 이름은 처음 등장한 순서대로 한 번만 반환한다."""
    records = [
        {"ok": False, "name": "worker-a"},
        {"ok": False, "name": "worker-b"},
        {"ok": False, "name": "worker-a"},
        {"ok": False, "name": "worker-c"},
    ]

    assert agent_aggregate.down_names(records) == ["worker-a", "worker-b", "worker-c"]


def test_down_names_preserves_original_name_including_whitespace():
    """유효한 이름의 공백과 원래 표기는 결과에 그대로 보존한다."""
    records = [{"ok": False, "name": " worker-a "}]

    assert agent_aggregate.down_names(records) == [" worker-a "]
