"""agent_aggregate 경계 테스트 (릴레이 2010 w3, T2).

기존 테스트가 다루지 않는 failure_cause_top_1840 과
failure_cause_summary 의 순수 경계만 검증한다.
네트워크·파일 접근 없음.
"""

import agent_aggregate as agg


def test_top_1840_empty_and_ok_only_are_none_zero():
    assert agg.failure_cause_top_1840(None) == (None, 0)
    assert agg.failure_cause_top_1840([]) == (None, 0)
    assert agg.failure_cause_top_1840([{"ok": True, "error": "timeout"}]) == (None, 0)
    # ok 가 truthy 면 실패 텍스트가 있어도 세지 않는다.
    assert agg.failure_cause_top_1840([{"ok": 1, "error": "dns failure"}]) == (None, 0)


def test_top_1840_tie_keeps_counts_order():
    records = [
        {"error": "selector not found"},
        {"error": "connection refused"},
        {"error": "request timeout"},
    ]
    # 동률(각 1건)이면 timeout > network > selector 순서를 유지한다.
    assert agg.failure_cause_top_1840(records) == ("timeout", 1)
    records_without_timeout = records[:2]
    assert agg.failure_cause_top_1840(records_without_timeout) == ("network", 1)


def test_top_1840_majority_and_malformed_records():
    records = [
        "junk",
        None,
        42,
        {"error": "no such element"},
        {"detail": "셀렉터 요소 없음"},
        {"error": "timeout"},
        {"ok": True, "error": "selector not found"},
    ]
    assert agg.failure_cause_top_1840(records) == ("selector", 2)


def test_top_1840_error_takes_priority_over_detail_and_empty_error_falls_back():
    # error 가 있으면 detail 은 무시된다.
    assert agg.failure_cause_top_1840(
        [{"error": "dns lookup failed", "detail": "timeout"}]
    ) == ("network", 1)
    # error 가 빈 문자열이면 detail 로 폴백한다.
    assert agg.failure_cause_top_1840(
        [{"error": "", "detail": "시간 초과"}]
    ) == ("timeout", 1)
    # 둘 다 없으면 other 로 집계된다.
    assert agg.failure_cause_top_1840([{}]) == ("other", 1)


def test_summary_empty_and_ok_only_are_empty_list():
    assert agg.failure_cause_summary(None) == []
    assert agg.failure_cause_summary([]) == []
    assert agg.failure_cause_summary([{"ok": True, "error": "timeout"}]) == []
    assert agg.failure_cause_summary(["junk", None, 7]) == []


def test_summary_sorts_by_count_desc_and_omits_zero_causes():
    records = [
        {"error": "timeout"},
        {"error": "connection reset"},
        {"error": "dns failure"},
        {"error": "network unreachable"},
        {"error": "mystery boom"},
    ]
    summary = agg.failure_cause_summary(records)
    assert [(cause, count) for cause, count, _share in summary] == [
        ("network", 3),
        ("timeout", 1),
        ("other", 1),
    ]
    # 0건인 selector 는 빠진다.
    assert "selector" not in [cause for cause, _count, _share in summary]


def test_summary_tie_keeps_counts_order_and_shares_sum_to_one():
    records = [
        {"error": "unexpected exit"},
        {"error": "selector not found"},
        {"error": "connection refused"},
        {"error": "timed out"},
    ]
    summary = agg.failure_cause_summary(records)
    assert [cause for cause, _count, _share in summary] == [
        "timeout",
        "network",
        "selector",
        "other",
    ]
    assert all(count == 1 for _cause, count, _share in summary)
    assert all(share == 0.25 for _cause, _count, share in summary)
    assert sum(share for _cause, _count, share in summary) == 1.0


def test_summary_single_failure_share_is_one_and_malformed_ignored():
    records = [None, "junk", {"ok": True, "error": "timeout"}, {"error": "타임아웃"}]
    assert agg.failure_cause_summary(records) == [("timeout", 1, 1.0)]
