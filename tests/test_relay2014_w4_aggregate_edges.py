"""Relay 2014 w4: agent_aggregate 경계 테스트.

기존 파일이 다루지 않은 failure_cause_summary / failure_cause_top_1840 의
정렬·동률·빈 입력과 approved_patch 의 엄격한 승인 판정을 고정한다.
네트워크·서버 없이 순수 함수만 호출한다.
"""
import agent_aggregate as agg
import patch_guard


def test_failure_cause_summary_empty_ok_and_malformed_are_empty():
    assert agg.failure_cause_summary(None) == []
    assert agg.failure_cause_summary([]) == []
    records = [
        {"ok": True, "error": "timeout"},
        {"ok": 1, "error": "dns connection failed"},
        "junk",
        7,
        None,
    ]
    assert agg.failure_cause_summary(records) == []


def test_failure_cause_summary_ranks_by_count_and_drops_zero_causes():
    records = [
        {"ok": False, "error": "selector not found"},
        {"ok": False, "error": "no such element"},
        {"ok": False, "error": "request timeout"},
        {"ok": False, "error": "unexpected shard exit"},
    ]
    assert agg.failure_cause_summary(records) == [
        ("selector", 2, 0.5),
        ("timeout", 1, 0.25),
        ("other", 1, 0.25),
    ]


def test_failure_cause_summary_ties_keep_declared_cause_order():
    # 입력 순서를 선언 순서와 반대로 줘도 동률은 timeout→network→selector→other.
    records = [
        {"ok": False, "error": "mystery failure"},
        {"ok": False, "error": "selector missing"},
        {"ok": False, "error": "network unreachable"},
        {"ok": False, "error": "timed out"},
    ]
    assert agg.failure_cause_summary(records) == [
        ("timeout", 1, 0.25),
        ("network", 1, 0.25),
        ("selector", 1, 0.25),
        ("other", 1, 0.25),
    ]


def test_failure_cause_summary_shares_sum_to_one_and_detail_fallback():
    records = [
        {"ok": False, "error": "", "detail": "DNS lookup failed"},
        {"ok": False, "detail": "connection reset"},
        {"ok": False, "error": "timeout", "detail": "dns failure"},
    ]
    summary = agg.failure_cause_summary(records)
    assert summary == [("network", 2, 2 / 3), ("timeout", 1, 1 / 3)]
    assert sum(share for _, _, share in summary) == 1.0


def test_failure_cause_top_1840_none_case_majority_and_tie():
    assert agg.failure_cause_top_1840(None) == (None, 0)
    assert agg.failure_cause_top_1840([]) == (None, 0)
    assert agg.failure_cause_top_1840(
        [{"ok": True, "error": "timeout"}, "junk"]
    ) == (None, 0)
    majority = [
        {"ok": False, "error": "network down"},
        {"ok": False, "error": "dns error"},
        {"ok": False, "error": "timeout"},
    ]
    assert agg.failure_cause_top_1840(majority) == ("network", 2)
    tied = [
        {"ok": False, "error": "selector not found"},
        {"ok": False, "error": "timeout"},
    ]
    assert agg.failure_cause_top_1840(tied) == ("timeout", 1)


def test_approved_patch_requires_literal_true_and_matching_digest():
    patch = {"files": [{"path": "tests/test_demo.py", "content": "x = 1\n"}]}
    digest = patch_guard.patch_digest(patch)
    approved = {"patch_ready": True, "patch": {"sha256": digest}}
    assert agg.approved_patch(approved, patch) is True
    # truthy 값(1, "true")은 승인으로 치지 않는다.
    for ready in (1, "true", None):
        code = {"patch_ready": ready, "patch": {"sha256": digest}}
        assert agg.approved_patch(code, patch) is False
    # 보고서 patch 가 dict 가 아니거나 digest 가 어긋나면 거부한다.
    assert agg.approved_patch(
        {"patch_ready": True, "patch": "not-a-dict"}, patch
    ) is False
    assert agg.approved_patch(
        {"patch_ready": True, "patch": {"sha256": "0" * 64}}, patch
    ) is False
    assert agg.approved_patch({"patch_ready": True}, patch) is False
