"""agent_aggregate 경계 테스트 (릴레이 T2, 1807).

기존 파일들이 다루지 않는 순수 함수 경계만 검증한다:
classify_failure 우선순위, dominant_failure_cause 동률·비율,
finding_severity_tally 미지 심각도·형식 오류, capped_lines cap=0.
네트워크·파일 접근 없음.
"""

import agent_aggregate as agg


def test_classify_failure_cause_priority_and_case():
    # 여러 원인이 섞이면 timeout > network > selector 순서로 먼저 걸린 쪽이 이긴다.
    assert agg.classify_failure("connection timeout after dns lookup") == "timeout"
    assert agg.classify_failure("DNS failure: selector not found") == "network"
    assert agg.classify_failure("No Such Element in DOM") == "selector"
    # 한국어 바늘도 대소문자와 무관한 영문과 같은 경로를 탄다.
    assert agg.classify_failure("요청 시간 초과") == "timeout"
    assert agg.classify_failure("네트워크 연결 실패") == "network"
    assert agg.classify_failure("셀렉터 요소 없음") == "selector"


def test_classify_failure_non_string_and_blank_are_other():
    for bad in (None, 503, 12.5, b"timeout", ["timeout"], {"error": "timeout"}, "", "   "):
        assert agg.classify_failure(bad) == "other"
    assert agg.classify_failure("boom: unexpected shard exit") == "other"


def test_dominant_failure_cause_tie_share_and_none():
    # 실패가 없으면 None (None/빈/ok-only/비딕트 혼합 포함).
    assert agg.dominant_failure_cause(None) is None
    assert agg.dominant_failure_cause([]) is None
    assert agg.dominant_failure_cause([{"ok": True, "error": "timeout"}, "junk", 7]) is None
    # 동률이면 counts 순서(timeout 먼저)를 유지하고 share 는 count/total.
    tied = [{"error": "connection refused"}, {"error": "timed out"}]
    assert agg.dominant_failure_cause(tied) == ("timeout", 1, 0.5)
    # 한 원인이 전부면 share 1.0, ok 레코드는 분모에서 빠진다.
    unanimous = [{"ok": True}, {"detail": "selector missing"}, {"error": "not found"}]
    assert agg.dominant_failure_cause(unanimous) == ("selector", 2, 1.0)


def test_finding_severity_tally_unknown_and_malformed():
    records = [
        {"findings": [{"severity": "error"}, {"severity": "info"}, {"severity": "warn"}]},
        # 미지·누락·대문자 심각도는 warn 으로 접힌다 (swarm.finding 강제 변환과 동일).
        {"findings": [{"severity": "critical"}, {}, {"severity": "ERROR"}, {"severity": None}]},
        # 형식 오류는 조용히 건너뛴다: 비딕트 레코드, 비리스트 findings, 비딕트 finding.
        "junk",
        {"findings": {"severity": "error"}},
        {"findings": "error"},
        {"findings": ["error", None, 3]},
        {},
    ]
    assert agg.finding_severity_tally(records) == {
        "error": 1, "warn": 5, "info": 1, "total": 7,
    }
    assert agg.finding_severity_tally(None) == {"error": 0, "warn": 0, "info": 0, "total": 0}
    assert agg.finding_severity_tally([])["total"] == 0


def test_capped_lines_zero_cap_keeps_only_omission_note():
    assert agg.capped_lines(["a", "b", "c"], cap=0) == ["- … 외 3건 생략"]
    assert agg.capped_lines([], cap=0) == []
    # 정확히 cap 개수면 생략 안내가 붙지 않는다.
    assert agg.capped_lines(["a", "b"], cap=2) == ["- a", "- b"]
