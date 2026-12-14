import pytest
import swarm


def test_mask_short_value():
    """짧은 문자열 테스트"""
    assert swarm.mask("abc") == "…"
    assert swarm.mask("   abc   ") == "…"
    assert swarm.mask("") == "…"


def test_mask_exact_boundary():
    """정확히 8자 문자열 테스트"""
    assert swarm.mask("abcdefgh") == "…"
    assert swarm.mask("   abcdefgh   ") == "…"


def test_mask_long_value():
    """길이 8자 초과 문자열 테스트"""
    long_val = "abcdefghij"
    expected = "abcd…(10자)"
    assert swarm.mask(long_val) == expected
    assert swarm.mask(f"   {long_val}   ") == expected
    assert isinstance(swarm.mask(long_val), str)
