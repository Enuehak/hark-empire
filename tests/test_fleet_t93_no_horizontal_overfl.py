import pytest
import agent_ui

def test_오버플로가_0이고_토큰도_0이면_통과():
    """오버플로가 0이고 허용치도 0이면 True를 반환한다."""
    assert agent_ui.no_horizontal_overflow(0, 0) is True

def test_오버플로가_음수이면_실패():
    """오버플로가 음수이면 False를 반환한다."""
    assert agent_ui.no_horizontal_overflow(-1, 0) is False

def test_오버플로가_토큰을_초과하면_실패():
    """오버플로가 허용치를 초과하면 False를 반환한다."""
    assert agent_ui.no_horizontal_overflow(10, 5) is False
