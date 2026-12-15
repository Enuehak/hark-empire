import pytest
import agent_ui


@pytest.mark.parametrize(
    "viewport, expected",
    [
        ({"width": 1920, "height": 1080}, 2073600),
        ({"width": "800", "height": "600"}, 480000),
        ((1024, 768), 786432),
    ],
)
def test_viewport_area_valid_dimensions(viewport, expected):
    """유효한 너비와 높이의 곱을 반환한다."""
    assert agent_ui.viewport_area(viewport) == expected


@pytest.mark.parametrize(
    "viewport",
    [
        {},
        {"width": 100},
        {"height": 100},
        (100,),
        (None, None),
        ("invalid", 100),
    ],
)
def test_viewport_area_missing_or_invalid_dimensions(viewport):
    """빠르거나 유효하지 않은 크기는 0을 반환한다."""
    assert agent_ui.viewport_area(viewport) == 0


@pytest.mark.parametrize(
    "viewport",
    [
        {"width": 0, "height": 100},
        {"width": 100, "height": 0},
        {"width": -100, "height": 100},
        {"width": 100, "height": -100},
        (0, 100),
        (100, -1),
    ],
)
def test_viewport_area_non_positive_dimensions(viewport):
    """0 이하의 크기는 0을 반환한다."""
    assert agent_ui.viewport_area(viewport) == 0
