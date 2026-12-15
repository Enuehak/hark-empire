import pytest
import swarm


def test_오류_심각도만_영역별로_집계한다():
    """오류 심각도 항목만 영역별 개수로 집계한다."""
    shards = [
        {
            "findings": [
                {"severity": "error", "area": "api"},
                {"severity": "warning", "area": "api"},
                {"severity": "info", "area": "ui"},
            ]
        }
    ]

    assert swarm.error_area_counts(shards) == {"api": 1}


def test_영역_문자열을_정렬해_결정론적_순서로_반환한다():
    """영역 집계 결과의 키는 사전순으로 정렬된다."""
    shards = [
        {"findings": [{"severity": "error", "area": "worker"}]},
        {"findings": [{"severity": "error", "area": "api"}]},
        {"findings": [{"severity": "error", "area": "ui"}]},
    ]

    assert list(swarm.error_area_counts(shards)) == ["api", "ui", "worker"]


def test_누락되거나_잘못된_영역은_unknown으로_묶는다():
    """영역이 없거나 공백이거나 문자열이 아니면 unknown으로 처리한다."""
    shards = [
        {
            "findings": [
                {"severity": "error"},
                {"severity": "error", "area": "   "},
                {"severity": "error", "area": None},
                {"severity": "error", "area": 123},
            ]
        }
    ]

    assert swarm.error_area_counts(shards) == {"unknown": 4}


def test_양쪽_공백을_제거한_영역을_사용한다():
    """영역 문자열의 양쪽 공백은 제거한 후 집계 기준으로 사용한다."""
    shards = [
        {
            "findings": [
                {"severity": "error", "area": "  api  "},
                {"severity": "error", "area": "api\t"},
            ]
        }
    ]

    assert swarm.error_area_counts(shards) == {"api": 2}


def test_잘못된_레코드와_찾기목록은_건너뛴다():
    """딕셔너리가 아닌 레코드와 목록이 아닌 findings는 안전하게 무시한다."""
    shards = [
        None,
        "not-a-dict",
        {"findings": None},
        {"findings": {"severity": "error", "area": "api"}},
        {"findings": [None, "not-a-dict", {"severity": "warning", "area": "api"}]},
    ]

    assert swarm.error_area_counts(shards) == {}


def test_빈_입력과_none은_빈_결과를_반환한다():
    """빈 목록과 None 입력은 빈 집계 결과를 반환한다."""
    assert swarm.error_area_counts([]) == {}
    assert swarm.error_area_counts(None) == {}


def test_입력_데이터를_변경하지_않는다():
    """집계 과정에서 입력된 셰드와 finding 데이터는 변경되지 않는다."""
    shards = [
        {
            "findings": [
                {"severity": "error", "area": " api "},
                {"severity": "warning", "area": "ui"},
            ]
        }
    ]
    original = [
        {
            "findings": [
                {"severity": "error", "area": " api "},
                {"severity": "warning", "area": "ui"},
            ]
        }
    ]

    swarm.error_area_counts(shards)

    assert shards == original
