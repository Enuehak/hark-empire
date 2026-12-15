import pytest
import shot


def test_landscape_when_width_is_greater_than_height():
    """너비가 높이보다 크면 가로 방향으로 분류한다."""
    assert shot.viewport_orientation({"width": 1920, "height": 1080}) == "landscape"


def test_portrait_when_height_is_greater_than_width():
    """높이가 너비보다 크면 세로 방향으로 분류한다."""
    assert shot.viewport_orientation({"width": 1080, "height": 1920}) == "portrait"


def test_square_when_width_equals_height():
    """너비와 높이가 같으면 정사각형으로 분류한다."""
    assert shot.viewport_orientation({"width": 1024, "height": 1024}) == "square"


def test_numeric_strings_are_converted_to_integers():
    """숫자 문자열도 정수로 변환하여 방향을 분류한다."""
    assert shot.viewport_orientation({"width": "800", "height": "600"}) == "landscape"
