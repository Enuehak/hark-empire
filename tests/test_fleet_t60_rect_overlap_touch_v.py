"""Offline boundary tests for agent_ui.rect_overlap_touch_verdict."""

import pytest

import agent_ui as ui


def _rect(x=0, y=0, width=44, height=44):
    return {"x": x, "y": y, "width": width, "height": height}


def test_exact_horizontal_edge_contact_is_not_overlap_and_passes_touch_rule():
    verdict = ui.rect_overlap_touch_verdict(_rect(), _rect(x=44))

    assert verdict == {
        "overlap_area": 0.0,
        "overlap_width": 0.0,
        "overlap_height": 0.0,
        "overlaps": False,
        "a_touch_ok": True,
        "b_touch_ok": True,
        "min_touch": 44.0,
        "ok": True,
    }


def test_exact_vertical_edge_contact_is_not_overlap():
    verdict = ui.rect_overlap_touch_verdict(_rect(), _rect(y=44))

    assert verdict["overlaps"] is False
    assert verdict["overlap_area"] == 0.0
    assert verdict["a_touch_ok"] is True
    assert verdict["b_touch_ok"] is True
    assert verdict["ok"] is True


def test_small_positive_overlap_fails_even_when_both_targets_are_large_enough():
    verdict = ui.rect_overlap_touch_verdict(_rect(), _rect(x=43.5))

    assert verdict["overlap_width"] == 0.5
    assert verdict["overlap_height"] == 44.0
    assert verdict["overlap_area"] == 22.0
    assert verdict["overlaps"] is True
    assert verdict["a_touch_ok"] is True
    assert verdict["b_touch_ok"] is True
    assert verdict["ok"] is False


def test_dimension_just_below_minimum_fails_touch_rule():
    small = _rect(width=43.99)
    separated = _rect(x=100)

    verdict = ui.rect_overlap_touch_verdict(small, separated)

    assert verdict["overlaps"] is False
    assert verdict["a_touch_ok"] is False
    assert verdict["b_touch_ok"] is True
    assert verdict["ok"] is False


def test_left_top_and_right_bottom_coordinate_spellings_are_supported():
    a = {"left": 1, "top": 2, "width": 44, "height": 44}
    b = {"x": 45, "y": 2, "right": 89, "bottom": 46}

    verdict = ui.rect_overlap_touch_verdict(a, b)

    assert verdict["overlaps"] is False
    assert verdict["a_touch_ok"] is True
    assert verdict["b_touch_ok"] is True
    assert verdict["ok"] is True


@pytest.mark.parametrize(
    "invalid_rect",
    [
        None,
        [],
        {"x": 0, "y": 0, "height": 44},
        {"x": float("nan"), "y": 0, "width": 44, "height": 44},
        {"x": 0, "y": 0, "width": "wide", "height": 44},
    ],
)
def test_invalid_rectangle_fails_closed(invalid_rect):
    verdict = ui.rect_overlap_touch_verdict(invalid_rect, _rect(x=100))

    assert verdict["overlap_area"] == 0.0
    assert verdict["overlaps"] is False
    assert verdict["a_touch_ok"] is False
    assert verdict["b_touch_ok"] is True
    assert verdict["ok"] is False


@pytest.mark.parametrize(
    "invalid_min_touch",
    [None, "not numeric", -1, float("inf")],
)
def test_invalid_min_touch_falls_back_to_44_pixels(invalid_min_touch):
    verdict = ui.rect_overlap_touch_verdict(
        _rect(width=43), _rect(x=100), min_touch=invalid_min_touch
    )

    assert verdict["min_touch"] == 44.0
    assert verdict["a_touch_ok"] is False
    assert verdict["b_touch_ok"] is True
    assert verdict["ok"] is False
