import pytest
import agent_ui


def test_흑백_대비_최대값과_통과_판정():
    """검은색과 흰색의 대비는 21이며 AA와 AAA를 모두 통과한다."""
    result = agent_ui.contrast_ratio_verdict("#000000", "#ffffff")
    assert result["ratio"] == 21.0
    assert result["foreground_luminance"] == 0.0
    assert result["background_luminance"] == 1.0
    assert result["aa_threshold"] == 4.5
    assert result["aaa_threshold"] == 7.0
    assert result["aa"] is True
    assert result["aaa"] is True
    assert result["ok"] is True


def test_동일색상_대비_최소값과_큰글자_임계값():
    """동일 색상은 대비 1이며 큰 글자 임계값 3.0/4.5를 적용해도 실패한다."""
    result = agent_ui.contrast_ratio_verdict((255, 255, 255), "#fff", large_text=True)
    assert result["ratio"] == 1.0
    assert result["foreground_luminance"] == result["background_luminance"]
    assert result["aa_threshold"] == 3.0
    assert result["aaa_threshold"] == 4.5
    assert result["aa"] is False
    assert result["aaa"] is False
    assert result["ok"] is False


def test_중간_회색_대비와_큰글자_AA_통과():
    """#767676과 흰색은 일반 텍스트 AA를 통과하는 경계 대비를 가진다."""
    normal = agent_ui.contrast_ratio_verdict("#767676", "ffffff")
    large = agent_ui.contrast_ratio_verdict("#767676", "ffffff", large_text=True)
    assert normal["ratio"] == pytest.approx(4.54, abs=0.01)
    assert normal["aa"] is True
    assert normal["ok"] is True
    assert large["aa_threshold"] == 3.0
    assert large["aaa_threshold"] == 4.5
    assert large["aaa"] is True


@pytest.mark.parametrize("foreground,background", [
    ("#gggggg", "#ffffff"),
    ("#12", "#ffffff"),
    ("#12345", "#ffffff"),
    (None, "#ffffff"),
    ("#000000", 12345),
    ((256, 0, 0), "#ffffff"),
    ((-1, 0, 0), "#ffffff"),
    ((True, 0, 0), "#ffffff"),
    ((0, 0), "#ffffff"),
    ((float("inf"), 0, 0), "#ffffff"),
])
def test_파싱_불가_색상은_절대_통과하지_않는다(foreground, background):
    """파싱할 수 없는 색상은 수치 필드가 None이고 모든 판정이 False이다."""
    result = agent_ui.contrast_ratio_verdict(foreground, background)
    assert result["ratio"] is None
    assert result["foreground_luminance"] is None
    assert result["background_luminance"] is None
    assert result["aa"] is False
    assert result["aaa"] is False
    assert result["ok"] is False


def test_파싱_불가_색상에도_큰글자_임계값_유지():
    """잘못된 입력이어도 large_text에 따른 임계값은 그대로 반환된다."""
    result = agent_ui.contrast_ratio_verdict("invalid", "#ffffff", large_text=True)
    assert result["aa_threshold"] == 3.0
    assert result["aaa_threshold"] == 4.5
    assert result["ok"] is False
