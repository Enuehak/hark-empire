"""T2 1810 w3 · swarm 경계 테스트 (기존 스위트와 중복 없는 것만).

대상: page_visit_findings 임계값 · curl_phases 표본 수/형식 ·
shard_intel 미지 주제 · emit 마크다운 상한 · dicts 직접 호출.
네트워크·브라우저·서브프로세스는 전부 가짜로 바꾼다.
"""
from __future__ import annotations

import json
from types import SimpleNamespace

import swarm


def test_page_visit_findings_thresholds_are_strictly_greater_than():
    base = {"path": "/", "status": 399, "marker": "Jake", "marker_found": None,
            "load_ms": swarm.TOTAL_BUDGET_MS, "console_errors": []}
    # 399 는 오류가 아니고, 예산과 정확히 같은 로드는 초과가 아니며,
    # marker_found=None(미측정)은 표식 없음(False)과 다르다.
    assert swarm.page_visit_findings("home", base, "desktop") == []

    over = dict(base, status=400, marker_found=False,
                load_ms=swarm.TOTAL_BUDGET_MS + 1)
    result = swarm.page_visit_findings("home", over, "desktop")
    assert [f["severity"] for f in result] == ["error", "warn", "warn"]
    assert "HTTP 400" in result[0]["item"]

    # status 가 아예 없으면(0 취급) HTTP 오류로 보고한다.
    missing = swarm.page_visit_findings("home", {"path": "/x"}, "mobile")
    assert len(missing) == 1 and missing[0]["severity"] == "error"
    assert "/x -> None" in missing[0]["detail"]


def test_curl_phases_nonpositive_n_never_spawns(monkeypatch):
    calls = []
    monkeypatch.setattr(swarm.subprocess, "run",
                        lambda *a, **k: calls.append(a))
    monkeypatch.setattr(swarm.time, "sleep", lambda *_a: calls.append("sleep"))

    assert swarm.curl_phases("https://example.invalid", n=0) == []
    assert swarm.curl_phases("https://example.invalid", n=-3) == []
    assert calls == []


def test_curl_phases_malformed_output_becomes_err_sample(monkeypatch):
    results = iter([
        # 6개 필드지만 숫자가 아님 → float 변환 실패도 ERR 표본으로 흡수
        SimpleNamespace(returncode=0, stdout="200 fast 0.02 0.03 0.04 0.05", stderr=""),
        # 필드가 7개 → 형식 불일치, stderr 가 비면 기본 문구
        SimpleNamespace(returncode=0, stdout="200 0.01 0.02 0.03 0.04 0.05 extra", stderr=""),
        # returncode!=0 인데 stdout 이 그럴듯해도 성공으로 세지 않음
        SimpleNamespace(returncode=7, stdout="200 0.01 0.02 0.03 0.04 0.05",
                        stderr="x" * 200),
    ])
    monkeypatch.setattr(swarm.subprocess, "run", lambda *a, **k: next(results))
    monkeypatch.setattr(swarm.time, "sleep", lambda *_a: None)

    samples = swarm.curl_phases("https://example.invalid", n=3)

    assert samples[0]["code"] == "ERR" and "ValueError" in samples[0]["error"]
    assert samples[1] == {"code": "ERR", "error": "curl failed"}
    assert samples[2]["code"] == "ERR" and len(samples[2]["error"]) == 120


def test_shard_intel_unknown_topic_writes_empty_report_without_searching(tmp_path, monkeypatch):
    out = tmp_path / "out"
    out.mkdir()
    monkeypatch.setattr(swarm, "OUT", out)

    def forbidden(*_a, **_k):
        raise AssertionError("미지 주제는 검색을 호출하면 안 된다")

    monkeypatch.setattr(swarm, "gh_search", forbidden)

    rec = swarm.shard_intel("intel-unknown", "no-such-topic")

    assert rec["ok"] is False  # 저장소 0곳이라 측정 성공으로 세지 않는다
    assert rec["findings"] == []  # 실패한 질의도 0개라 '전부 실패' 오류도 없다
    assert rec["metrics"] == {"topic": "no-such-topic", "queries": 0, "repos": 0,
                              "active_120d": 0, "top": "", "errors": 0}
    document = json.loads((out / "intel-no-such-topic.json").read_text())
    assert document["repos"] == [] and document["queries"] == []
    assert "저장소 0곳" in (out / "intel-no-such-topic.md").read_text()


def test_emit_markdown_caps_listing_at_twelve_but_json_keeps_all(tmp_path, monkeypatch):
    out = tmp_path / "out"
    monkeypatch.setattr(swarm, "OUT", out)
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    findings = [swarm.finding("ui", f"item-{i}", "d", severity="info") for i in range(13)]

    rec = swarm.emit("cap", "ui", True, {}, findings)

    assert len(rec["findings"]) == 13
    saved = json.loads((out / "shard-cap.json").read_text())
    assert len(saved["findings"]) == 13
    md = (out / "shard-cap.md").read_text()
    # info 심각도는 오류/경고 어느 쪽으로도 세지 않지만 목록에는 남는다.
    assert "**발견 13건** (오류 0 / 경고 0)" in md
    assert md.count("- [info] item-") == 12
    assert "item-12" not in md


def test_dicts_only_accepts_a_list_of_dicts():
    keep = {"a": 1}
    assert swarm.dicts([keep, "x", None, ["nested"], 3]) == [keep]
    # tuple·dict·문자열은 list 가 아니므로 통째로 버린다 (원소를 풀지 않음).
    assert swarm.dicts((keep,)) == []
    assert swarm.dicts({"a": keep}) == []
    assert swarm.dicts("boom") == []
    assert swarm.dicts(None) == []
    assert swarm.dicts([]) == []
