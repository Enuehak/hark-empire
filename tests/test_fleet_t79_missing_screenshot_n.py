import pytest

import agent_ui


def test_missing_screenshot_names_returns_missing_only():
    """기존 파일이 없으면 모든 예상 파일 이름이 반환된다."""
    assert agent_ui.missing_screenshot_names([], ["login"], ["mobile"]) == ["login-mobile.png"]


def test_missing_screenshot_names_excludes_existing():
    """이미 존재하는 파일 이름은 결과에서 제외된다."""
    assert agent_ui.missing_screenshot_names(["login-mobile.png"], ["login"], ["mobile"]) == []


def test_missing_screenshot_names_sorted_and_deduplicated():
    """결과는 정렬되고 중복이 제거된다."""
    assert agent_ui.missing_screenshot_names(["a-1.png"], ["a", "a"], ["1", "2"]) == ["a-2.png"]
