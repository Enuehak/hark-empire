import pytest
import agent_ui


def test_score_percent_returns_zero_for_non_positive_possible():
    """가능 점수가 0 이하이면 0점을 반환한다."""
    assert agent_ui.score_percent(10, 0) == 0
    assert agent_ui.score_percent(10, -5) == 0


def test_score_percent_clamps_to_zero_and_one_hundred():
    """획득 점수가 범위를 벗어나면 0점 또는 100점으로 보정한다."""
    assert agent_ui.score_percent(-10, 100) == 0
    assert agent_ui.score_percent(110, 100) == 100


def test_score_percent_rounds_to_nearest_integer():
    """백분율을 가장 가까운 정수로 반올림한다."""
    assert agent_ui.score_percent(1, 3) == 33
    assert agent_ui.score_percent(2, 3) == 67
    assert agent_ui.score_percent(1, 2) == 50
