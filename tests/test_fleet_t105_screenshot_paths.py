import pytest

import shot


def test_screenshot_paths_returns_desktop_and_mobile(tmp_path):
    """기본 경로에 데스크톱과 모바일 스크린샷 경로를 반환한다."""
    result = shot.screenshot_paths(tmp_path / "screenshot")
    assert result == [str(tmp_path / "screenshot_desktop.png"), str(tmp_path / "screenshot_mobile.png")]


def test_screenshot_paths_strips_whitespace_from_base():
    """base 앞뒤 공백을 제거한 후 파일 이름을 생성한다."""
    result = shot.screenshot_paths("  report  ")
    assert result == ["report_desktop.png", "report_mobile.png"]


def test_screenshot_paths_raises_value_error_for_empty_base():
    """빈 문자열을 base로 전달하면 ValueError를 발생시킨다."""
    with pytest.raises(ValueError, match="base must not be empty"):
        shot.screenshot_paths("")
