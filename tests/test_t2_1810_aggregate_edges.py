"""T2 aggregate 순수 함수 경계 테스트 (네트워크 없음)."""

import agent_aggregate as agg


def test_classify_failure_non_string_and_precedence():
    assert agg.classify_failure(None) == "other"
    assert agg.classify_failure(503) == "other"
    assert agg.classify_failure("   ") == "other"
    # timeout 규칙이 network보다 먼저라 두 단서가 있어도 timeout으로 고정된다.
    assert agg.classify_failure("connection timeout") == "timeout"
    assert agg.classify_failure("DNS 연결 실패") == "network"
    assert agg.classify_failure("셀렉터 요소 없음") == "selector"


def test_dominant_failure_cause_empty_and_ok_only_are_none():
    assert agg.dominant_failure_cause(None) is None
    assert agg.dominant_failure_cause([]) is None
    assert agg.dominant_failure_cause([{"ok": True, "error": "timeout"}, "bad"]) is None


def test_dominant_failure_cause_tie_keeps_declared_order_and_share():
    records = [
        {"ok": False, "error": "network down"},
        {"ok": False, "detail": "request timed out"},
        {"ok": False, "error": "selector missing"},
        {"ok": True, "error": "timeout"},
    ]
    assert agg.dominant_failure_cause(records) == ("timeout", 1, 1 / 3)


def test_finding_severity_tally_skips_malformed_and_defaults_unknown_to_warn():
    records = [
        None,
        {"findings": "not-a-list"},
        {"findings": [None, "bad", {"severity": "error"}, {"severity": "info"},
                      {"severity": "critical"}, {}]},
        {"findings": [{"severity": "warn"}]},
    ]
    assert agg.finding_severity_tally(records) == {
        "error": 1,
        "warn": 3,
        "info": 1,
        "total": 5,
    }
    assert agg.finding_severity_tally(None) == {
        "error": 0,
        "warn": 0,
        "info": 0,
        "total": 0,
    }


def test_capped_lines_zero_cap_reports_all_items_omitted():
    assert agg.capped_lines(["a", "b"], cap=0) == ["- … 외 2건 생략"]
    assert agg.capped_lines([], cap=0) == []


def test_syntax_check_reports_bad_file_relative_to_custom_root(tmp_path):
    package = tmp_path / "pkg"
    package.mkdir()
    (package / "good.py").write_text("value = 1\n")
    (package / "bad.py").write_text("def broken(:\n")
    result = agg.syntax_check("pkg", root=tmp_path)
    assert result["rc"] == 1
    assert "pkg/bad.py:1:" in result["out"]
    assert "good.py" not in result["out"]
