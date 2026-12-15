import model_rate_limit
import pytest


def test_기본_잔여량_계산():
    """used와 in_flight를 차감한 잔여량을 반환한다."""
    assert model_rate_limit.remaining_capacity(100, 30) == 70
    assert model_rate_limit.remaining_capacity(100, 30, 20) == 50
    assert model_rate_limit.remaining_capacity(100, 30, in_flight=0) == 70


def test_잔여량은_음수가_되지_않는다():
    """사용량과 진행 중 요청이 한도를 초과해도 0을 반환한다."""
    assert model_rate_limit.remaining_capacity(10, 10) == 0
    assert model_rate_limit.remaining_capacity(10, 11) == 0
    assert model_rate_limit.remaining_capacity(10, 5, 6) == 0
    assert model_rate_limit.remaining_capacity(0, 0, 0) == 0


def test_잘못된_입력은_ValueError를_발생시킨다():
    """bool, NaN, inf, 음수, 비숫자 입력은 ValueError를 발생시킨다."""
    for bad in (True, False, float("nan"), float("inf"), float("-inf"), -1, "10", None):
        with pytest.raises(ValueError):
            model_rate_limit.remaining_capacity(bad, 0)
        with pytest.raises(ValueError):
            model_rate_limit.remaining_capacity(10, bad)
        with pytest.raises(ValueError):
            model_rate_limit.remaining_capacity(10, 0, bad)
