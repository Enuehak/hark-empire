import pytest

import agent_aggregate


def test_capped_lines_returns_bullets_for_items():
    """아이템 리스트를 마크다운 불릿 리스트로 반환한다."""
    assert agent_aggregate.capped_lines(["a", "b"]) == ["- a", "- b"]


def test_capped_lines_appends_omission_note_when_exceeding_cap():
    """캡을 초과하면 생략 건수를 표기한다."""
    assert agent_aggregate.capped_lines(["a", "b", "c"], cap=2) == [
        "- a",
        "- b",
        "- … 외 1건 생략",
    ]


def test_capped_lines_handles_empty_and_none():
    """빈 리스트와 None을 안전하게 처리한다."""
    assert agent_aggregate.capped_lines([]) == []
    assert agent_aggregate.capped_lines(None) == []
