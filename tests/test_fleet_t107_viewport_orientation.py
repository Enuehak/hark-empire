import pytest

import shot


@pytest.mark.parametrize(
    ("viewport", "expected"),
    [
        ({"width": " 00360 ", "height": "768"}, "portrait"),
        ({"width": 0, "height": 1}, "portrait"),
        ({"width": 360.9, "height": 360.1}, "square"),
        ({"width": 2**53 + 1, "height": 2**53}, "landscape"),
        ({"width": 2**53, "height": 2**53 + 1}, "portrait"),
    ],
)
def test_viewport_orientation_handles_dimension_boundaries(viewport, expected):
    assert shot.viewport_orientation(viewport) == expected


@pytest.mark.parametrize(
    ("viewport", "error"),
    [
        ({"width": 360}, KeyError),
        ({"width": "wide", "height": 500}, ValueError),
    ],
)
def test_viewport_orientation_rejects_missing_or_non_integer_dimensions(viewport, error):
    with pytest.raises(error):
        shot.viewport_orientation(viewport)
