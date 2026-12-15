"""agent_aggregate 경계 테스트 (릴레이 T2, 1814).

기존 파일이 다루지 않는 순수 함수 경계만 검증한다:
surface_status_counts 의 엄격한 bool 판정, capped_lines 기본 cap 경계와
이터러블 입력, dominant_failure_cause 의 other 다수·detail 폴백.
네트워크·파일 접근 없음.
"""

import agent_aggregate as agg


def test_surface_status_counts_requires_real_bools():
    records = [
        {"name": "home", "ok": True},
        {"name": "workers-ui", "ok": False},
        # 1/0/"true"/None/누락은 bool 이 아니므로 healthy/down 으로 접지 않고 unknown.
        {"name": "a", "ok": 1},
        {"name": "b", "ok": 0},
        {"name": "c", "ok": "true"},
        {"name": "d", "ok": None},
        {"name": "e"},
    ]
    assert agg.surface_status_counts(records) == {
        "ok": 1, "down": 1, "unknown": 5, "total": 7,
    }


def test_surface_status_counts_skips_non_dicts_and_empty_inputs():
    zero = {"ok": 0, "down": 0, "unknown": 0, "total": 0}
    assert agg.surface_status_counts(None) == zero
    assert agg.surface_status_counts([]) == zero
    # 비딕트 행은 total 에도 들어가지 않는다.
    assert agg.surface_status_counts(["junk", 7, None, ["ok"]]) == zero
    # 제너레이터 입력도 한 번 순회해 집계한다.
    rows = ({"ok": ok} for ok in (True, True, False))
    assert agg.surface_status_counts(rows) == {
        "ok": 2, "down": 1, "unknown": 0, "total": 3,
    }


def test_capped_lines_default_cap_boundary_and_iterables():
    eight = [f"item-{i}" for i in range(8)]
    # 기본 cap=8 과 정확히 같으면 생략 안내가 붙지 않는다.
    assert agg.capped_lines(eight) == [f"- {item}" for item in eight]
    # 9개째부터 안내 한 줄이 붙고 초과분 개수가 정확하다.
    nine = agg.capped_lines([*eight, "item-8"])
    assert nine[-1] == "- … 외 1건 생략"
    assert len(nine) == 9
    # 튜플·제너레이터·비문자열 항목도 문자열로 접어 불릿을 만든다.
    assert agg.capped_lines(("a", 3, None), cap=5) == ["- a", "- 3", "- None"]
    assert agg.capped_lines((x for x in "ab"), cap=1) == ["- a", "- … 외 1건 생략"]


def test_dominant_failure_cause_other_majority_and_detail_fallback():
    records = [
        # error 가 비면 detail 로 폴백해 분류한다.
        {"ok": False, "error": "", "detail": "connection refused"},
        {"ok": False, "error": "unexpected shard exit"},
        {"ok": False, "detail": "totally unknown boom"},
        {"ok": True, "error": "timeout"},
    ]
    cause, count, share = agg.dominant_failure_cause(records)
    assert (cause, count) == ("other", 2)
    assert share == 2 / 3
