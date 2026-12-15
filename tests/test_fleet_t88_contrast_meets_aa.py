import agent_ui
import pytest


def test_contrast_meets_aa_boundary_exact():
    """정확한 AA 기준값 4.6은 기준을 충족한다."""
    assert agent_ui.contrast_meets_aa(4.6) is True


def test_contrast_meets_aa_just_below_boundary():
    """기준값보다 낮은 대비율은 기준을 충족하지 않는다."""
    assert agent_ui.contrast_meets_aa(4.59) is False


@pytest.mark.parametrize("ratio", [None, "not-a-number", object()])
def test_contrast_meets_aa_rejects_invalid_measurements(ratio):
    """값이 없거나 숫자가 아닌 측정값은 기준을 충족하지 않는다."""
    assert agent_ui.contrast_meets_aa(ratio) is False


@pytest.mark.parametrize("ratio", [True, False])
def test_contrast_meets_aa_rejects_booleans(ratio):
    """불리언 값은 측정된 대비율로 인정하지 않는다."""
    assert agent_ui.contrast_meets_aa(ratio) is False


def test_contrast_meets_aa_accepts_numeric_string():
    """숫자 문자열은 유효한 대비율 measurement로 판정한다."""
    assert agent_ui.contrast_meets_aa("4.6") is True
