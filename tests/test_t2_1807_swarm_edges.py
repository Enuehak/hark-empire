"""T2 · swarm 순수 함수 경계 테스트 (1807 사이클2).

네트워크·브라우저 없이 dicts/finding/page_visit_findings/
summarize_failures/failure_text 의 정확한 경계값만 고정한다.
"""
from __future__ import annotations

import swarm


def test_dicts_rejects_non_list_containers_and_keeps_identity():
    a, b = {"x": 1}, {"y": 2}
    # tuple·dict·문자열·None 은 리스트가 아니므로 전부 버린다.
    assert swarm.dicts((a, b)) == []
    assert swarm.dicts({"a": a}) == []
    assert swarm.dicts("ab") == []
    assert swarm.dicts(None) == []
    assert swarm.dicts([]) == []
    # dict 원소는 복사 없이 같은 객체·순서로 남고, 나머지는 버린다.
    result = swarm.dicts([a, None, "s", 3, True, [b], b])
    assert result == [a, b]
    assert result[0] is a and result[1] is b


def test_finding_truncation_exact_boundaries():
    exact = swarm.finding("ui", "item", "d" * 600, "f" * 400, "error")
    assert exact["detail"] == "d" * 600
    assert exact["fix"] == "f" * 400
    assert exact["severity"] == "error"
    over = swarm.finding("ui", "item", "d" * 601, "f" * 401)
    assert over["detail"] == "d" * 600
    assert over["fix"] == "f" * 400
    assert over["severity"] == "warn"


def test_page_visit_findings_status_and_load_budget_boundaries():
    base = {"path": "/", "marker": "Jake", "marker_found": True,
            "console_errors": []}
    # 399 는 통과, load_ms 가 예산(3000)과 같으면 perf 경고 없음.
    ok = swarm.page_visit_findings(
        "home", {**base, "status": 399, "load_ms": swarm.TOTAL_BUDGET_MS},
        "desktop")
    assert ok == []
    # 400 부터 HTTP 오류, 예산+1ms 부터 perf 경고.
    bad = swarm.page_visit_findings(
        "home", {**base, "status": 400, "load_ms": swarm.TOTAL_BUDGET_MS + 1},
        "desktop")
    assert [f["severity"] for f in bad] == ["error", "warn"]
    # status 0/없음은 오류, marker_found=None(미측정)은 표식 경고 없음.
    zero = swarm.page_visit_findings(
        "home", {"path": "/", "status": 0, "marker": "Jake",
                 "marker_found": None, "load_ms": 0}, "mobile")
    assert len(zero) == 1 and zero[0]["severity"] == "error"


def test_summarize_failures_truthiness_and_name_fallback():
    shards = [
        {"shard": "ok-bool", "ok": True, "note": "timeout"},
        {"shard": "ok-int", "ok": 1, "note": "timeout"},
        {"shard": "zero", "ok": 0, "note": "timeout"},
        {"shard": "", "ok": "", "note": "connection refused"},
        {"ok": None, "note": "waiting for selector"},
        {"shard": 7, "note": "mystery"},
        "not-a-dict",
        None,
    ]
    out = swarm.summarize_failures(shards)
    assert out == {"timeout": ["zero"], "network": ["?"],
                   "selector": ["?"], "other": ["7"]}


def test_failure_text_lowercases_and_keeps_zero_status():
    rec = {"note": "TIMEOUT",
           "findings": [{"item": "Selector", "detail": "Missing"},
                        "junk", {"item": None, "detail": None}],
           "metrics": {"error": None, "reason": "DNS", "status": 0}}
    text = swarm.failure_text(rec)
    assert text == text.lower()
    assert "timeout" in text and "selector" in text and "missing" in text
    assert "dns" in text
    # status=0 은 None 이 아니므로 문자열에 남는다.
    assert text.rstrip().endswith("0")
    # metrics 가 dict 가 아니면 무시하고 note 만으로 동작한다.
    assert swarm.failure_text({"note": "SSL", "metrics": [1]}) == "ssl"
