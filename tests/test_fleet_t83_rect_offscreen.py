import pytest
import sys
sys.path.insert(0, "scripts")
import agent_ui


def test_rect_offscreen_beyond_right_margin():
    """오른쪽 마진을 벗어난 rect 반환 확인"""
    assert agent_ui.rect_offscreen({"x": 0, "y": 0, "right": 200, "bottom": 100},
                                     viewport_width=100, viewport_height=100, margin=10) is True


def test_rect_offscreen_negative_coordinate():
    """음수 좌표(rect가 화면 밖) 반환 확인"""
    assert agent_ui.rect_offscreen({"x": -10, "y": 0, "right": 50, "bottom": 50},
                                     viewport_width=100, viewport_height=100) is True


def test_rect_offscreen_valid_rect_inside():
    """화면 내 rect는 False 반환 확인"""
    assert agent_ui.rect_offscreen({"x": 10, "y": 10, "right": 50, "bottom": 50},
                                    viewport_width=100, viewport_height=100) is False
