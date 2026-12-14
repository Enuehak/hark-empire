import pytest
import agent_ui

def test_default_returns_all_viewports(monkeypatch):
    """UI_VIEWPORTS가 설정되지 않았을 때 모든 뷰포트를 반환한다."""
    monkeypatch.delenv("UI_VIEWPORTS", raising=False)
    result = agent_ui.viewports()
    assert len(result) == 3
    assert result[0][0] == "360"
    assert result[1][0] == "768"
    assert result[2][0] == "1440"

def test_desktop_setting_returns_only_desktop(monkeypatch):
    """UI_VIEWPORTS='desktop'이면 데스크톱 뷰포트만 반환한다."""
    monkeypatch.setenv("UI_VIEWPORTS", "desktop")
    result = agent_ui.viewports()
    assert len(result) == 1
    name, size, is_mobile = result[0]
    assert name == "1440"
    assert size == {"width": 1440, "height": 900}
    assert is_mobile is False

def test_whitespace_and_case_insensitivity(monkeypatch):
    """공백과 대소문자를 무시하고 모바일 뷰포트를 올바르게 반환한다."""
    monkeypatch.setenv("UI_VIEWPORTS", "  MoBiLe  ")
    result = agent_ui.viewports()
    assert len(result) == 1
    name, size, is_mobile = result[0]
    assert name == "360"
    assert size == {"width": 360, "height": 800}
    assert is_mobile is True
