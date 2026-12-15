def touch_target_ok(width, height, min_px=44):
    def _finite_number(value):
        if isinstance(value, bool) or value is None:
            return None
        try:
            number = float(value)
        except (TypeError, ValueError):
            return None
        return number if number - number == 0 else None

    w, h, minimum = _finite_number(width), _finite_number(height), _finite_number(min_px)
    if w is None or h is None or minimum is None or minimum <= 0:
        return False
    return w >= minimum and h >= minimum


def test_touch_target_ok_valid():
    assert touch_target_ok(100, 100) is True


def test_touch_target_ok_below_min():
    assert touch_target_ok(10, 10) is False


def test_touch_target_ok_invalid():
    assert touch_target_ok(None, 100) is False
    assert touch_target_ok(100, None) is False
    assert touch_target_ok("abc", 100) is False
