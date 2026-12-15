import pytest
import agent_ui


def test_유효하지_않은_입력은_invalid로_반환된다():
    """None, 문자열, 딕셔너리, 반복 불가능한 입력은 invalid=1로 처리된다."""
    expected = {"count": 0, "named": 0, "missing": [], "missing_count": 0, "coverage": 0.0, "duplicate_names": [], "invalid": 1, "ok": False}
    for bad in (None, "Send", b"Send", {"text": "Send"}, 123):
        assert agent_ui.accessible_name_coverage_verdict(bad) == expected


def test_빈_목록과_플레이스홀더만_있는_요소는_커버리지가_0이다():
    """빈 목록은 coverage 0.0이고 placeholder만 있는 요소는 이름 없음으로 본다."""
    empty = agent_ui.accessible_name_coverage_verdict([])
    assert empty == {"count": 0, "named": 0, "missing": [], "missing_count": 0, "coverage": 0.0, "duplicate_names": [], "invalid": 0, "ok": False}
    result = agent_ui.accessible_name_coverage_verdict([{"placeholder": "Search"}, {"alt": ""}, "   "])
    assert result["count"] == 3
    assert result["named"] == 0
    assert result["missing"] == [0, 1, 2]
    assert result["missing_count"] == 3
    assert result["coverage"] == 0.0
    assert result["ok"] is False


def test_우선순위와_공백_축소로_이름을_추출한다():
    """aria-label이 text보다 우선하고 공백은 하나로 축소되며 커버리지가 계산된다."""
    result = agent_ui.accessible_name_coverage_verdict([
        {"aria-label": "  Send   now ", "text": "Ignored"},
        {"text": "  Cancel "},
        {"aria_label": " ", "title": "Help\tme"},
        "  Plain   name ",
        {"value": "Submit"},
    ])
    assert result["count"] == 5
    assert result["named"] == 5
    assert result["missing"] == []
    assert result["coverage"] == 1.0
    assert result["invalid"] == 0
    assert result["ok"] is True


def test_대소문자_무시_중복과_잘못된_요소를_검출한다():
    """대소문자를 무시한 중복 이름과 문자열·딕셔너리가 아닌 요소가 invalid로 집계된다."""
    result = agent_ui.accessible_name_coverage_verdict([
        {"text": "Send"},
        {"aria-label": "send"},
        {"alt": "SEND"},
        42,
        None,
        {"text": "Cancel"},
    ])
    assert result["count"] == 6
    assert result["named"] == 4
    assert result["missing"] == [3, 4]
    assert result["missing_count"] == 2
    assert result["coverage"] == round(4 / 6, 4)
    assert result["duplicate_names"] == ["Send"]
    assert result["invalid"] == 2
    assert result["ok"] is False


def test_비문자열_값은_건너뛰고_다음_키를_사용한다():
    """딕셔너리 값 중 문자열이 아닌 값은 무시하고 이후 키의 유효한 이름을 사용한다."""
    result = agent_ui.accessible_name_coverage_verdict([
        {"aria-label": 123, "text": "Real name"},
        {"aria-labelledby": None, "inner_text": "Inner"},
        {"title": 0, "value": "Go"},
    ])
    assert result["named"] == 3
    assert result["missing"] == []
    assert result["coverage"] == 1.0
    assert result["ok"] is True
