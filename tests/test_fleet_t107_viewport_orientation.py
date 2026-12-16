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


def test_fractional_dimensions_are_not_truncated():
    """소수 치수를 절삭하면 정사각형으로 오분류되므로 그대로 비교한다."""
    assert shot.viewport_orientation({"width": 800.9, "height": 800.1}) == "landscape"
    assert shot.viewport_orientation({"width": 800.1, "height": 800.9}) == "portrait"
    assert shot.viewport_orientation({"width": 800.5, "height": 800.5}) == "square"


def test_decimal_strings_are_accepted():
    """소수 문자열도 숫자 문자열과 마찬가지로 변환해 분류한다."""
    assert shot.viewport_orientation({"width": "800.5", "height": "600"}) == "landscape"


@pytest.mark.parametrize(
    "viewport",
    [
        {"width": 0, "height": 0},
        {"width": 0, "height": 600},
        {"width": 800, "height": 0},
        {"width": -100, "height": 50},
        {"width": 800, "height": -1},
        {"width": float("inf"), "height": 600},
        {"width": 800, "height": float("nan")},
    ],
)
def test_non_positive_or_non_finite_dimensions_are_rejected(viewport):
    """0·음수·무한대·NaN 치수는 방향으로 분류하지 않고 거부한다."""
    with pytest.raises(ValueError):
        shot.viewport_orientation(viewport)


def test_boolean_dimensions_are_not_pixel_counts():
    """bool은 치수가 아니다: True를 1px로, False를 0px로 분류하면 안 된다."""
    with pytest.raises(ValueError):
        shot.viewport_orientation({"width": True, "height": 600})
    with pytest.raises(ValueError):
        shot.viewport_orientation({"width": 800, "height": True})
    with pytest.raises(ValueError):
        shot.viewport_orientation({"width": True, "height": True})


@pytest.mark.parametrize("value", ["inf", "-inf", "nan"])
def test_non_finite_string_dimensions_are_rejected(value):
    """문자열 'inf'·'nan'도 float 무한대·NaN과 똑같이 거부한다."""
    with pytest.raises(ValueError):
        shot.viewport_orientation({"width": value, "height": 600})
    with pytest.raises(ValueError):
        shot.viewport_orientation({"width": 800, "height": value})


def test_one_pixel_difference_decides_orientation():
    """1px 차이도 방향을 가른다."""
    assert shot.viewport_orientation({"width": 801, "height": 800}) == "landscape"
    assert shot.viewport_orientation({"width": 800, "height": 801}) == "portrait"


def test_extra_keys_are_ignored_and_missing_keys_raise():
    """추가 키는 무시하고, width·height가 없으면 KeyError를 그대로 낸다."""
    assert shot.viewport_orientation({"width": 800, "height": 600, "dpr": 2}) == "landscape"
    with pytest.raises(KeyError):
        shot.viewport_orientation({"width": 800})
    with pytest.raises(KeyError):
        shot.viewport_orientation({"height": 600})
