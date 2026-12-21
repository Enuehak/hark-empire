"""Offline edge tests for swarm planning, collection, and shard behavior."""
import io
import json
import urllib.error
from pathlib import Path
from types import SimpleNamespace

import pytest
import swarm


def _finding(area="ui", item="item", detail="detail", fix="fix", severity="error"):
    return {"area": area, "item": item, "detail": detail, "fix": fix, "severity": severity}


def _record(shard="sample", kind="probe", ok=True, findings=None, metrics=None):
    return {
        "shard": shard,
        "kind": kind,
        "ok": ok,
        "findings": findings or [],
        "metrics": metrics or {},
    }


class _FakeResponse:
    def __init__(self, status=200, body=b"{}"):
        self.status = status
        self.body = body

    def read(self, _limit=-1):
        return self.body

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False


class _FakePage:
    def __init__(self, spec=None):
        self.specs = list(spec) if isinstance(spec, list) else [spec]
        self.waits = []
        self.init_scripts = []
        self.screenshot_path = None

    def on(self, event, callback):
        if event == "console":
            callback(SimpleNamespace(type="error", text="console boom"))
            callback(SimpleNamespace(type="error", text="Failed to load resource"))
        elif event == "pageerror":
            callback(RuntimeError("page boom"))

    def goto(self, *_args, **_kwargs):
        return SimpleNamespace(status=200)

    def wait_for_timeout(self, milliseconds):
        self.waits.append(milliseconds)

    def title(self):
        return "Offline test page"

    def evaluate(self, _script):
        value = self.specs.pop(0) if self.specs else {}
        if isinstance(value, BaseException):
            raise value
        return value

    def inner_text(self, _selector):
        return "Jake test body"

    def screenshot(self, path):
        self.screenshot_path = Path(path)
        self.screenshot_path.write_bytes(b"fake screenshot")

    def add_init_script(self, script):
        self.init_scripts.append(script)


class _FakeContext:
    def __init__(self, browser):
        self.browser = browser
        self.closed = False

    def new_page(self):
        spec = next(self.browser.specs, {})
        page = _FakePage(spec)
        self.browser.pages.append(page)
        return page

    def close(self):
        self.closed = True


class _FakeBrowser:
    def __init__(self, specs=()):
        self.specs = iter(specs)
        self.pages = []
        self.context_options = []
        self.closed = False

    def new_context(self, **kwargs):
        self.context_options.append(kwargs)
        return _FakeContext(self)

    def close(self):
        self.closed = True


def _fake_sync_playwright(specs=()):
    browser = _FakeBrowser(specs)

    class _Manager:
        def __enter__(self):
            chromium = SimpleNamespace(launch=lambda **_kwargs: browser)
            return SimpleNamespace(chromium=chromium)

        def __exit__(self, *_args):
            return False

    return lambda: _Manager(), browser


def _write_json(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False))


def _read_matrix(output_path):
    lines = output_path.read_text().splitlines()
    matrix_line = next(line for line in lines if line.startswith("matrix="))
    return json.loads(matrix_line.split("=", 1)[1]), lines


def test_plan_accepts_list_matrices_and_case_insensitive_lane_tokens(tmp_path, monkeypatch):
    matrix_path = tmp_path / "matrix.json"
    records = [
        {"shard": "alpha-ui", "kind": "ui"},
        {"shard": "beta-check", "kind": "ruff"},
        {"shard": "gamma", "kind": "probe"},
    ]
    matrix_path.write_text(json.dumps(records))
    output_path = tmp_path / "github-output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output_path))

    assert swarm.plan_shards(" UI,\trUfF ", matrix_path) == 0
    matrix, lines = _read_matrix(output_path)

    assert matrix["include"] == records[:2]
    assert "count=2" in lines
    assert "names=alpha-ui,beta-check" in lines


def test_plan_empty_lane_selection_writes_an_empty_matrix_and_fails(tmp_path, monkeypatch):
    matrix_path = tmp_path / "matrix.json"
    matrix_path.write_text(json.dumps({"shards": [{"shard": "ui-a", "kind": "ui"}]}))
    output_path = tmp_path / "github-output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output_path))

    assert swarm.plan_shards("does-not-exist", matrix_path) == 1
    matrix, lines = _read_matrix(output_path)

    assert matrix == {"include": []}
    assert "count=0" in lines
    assert "names=" in lines


def test_plan_caps_matrix_at_twenty_entries_in_original_order(tmp_path, monkeypatch):
    matrix_path = tmp_path / "matrix.json"
    records = [{"shard": f"ui-{index:02}", "kind": "ui"} for index in range(21)]
    matrix_path.write_text(json.dumps({"shards": records}))
    output_path = tmp_path / "github-output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output_path))

    assert swarm.plan_shards("", matrix_path) == 0
    matrix, lines = _read_matrix(output_path)

    assert matrix["include"] == records[:20]
    assert "count=20" in lines
    assert "ui-20" not in next(line for line in lines if line.startswith("names="))


def test_plan_returns_one_for_invalid_json(tmp_path, monkeypatch, capsys):
    matrix_path = tmp_path / "bad.json"
    matrix_path.write_text("{not-json")
    monkeypatch.setenv("GITHUB_OUTPUT", str(tmp_path / "github-output"))

    assert swarm.plan_shards("", matrix_path) == 1
    assert "matrix 파일을 읽을 수 없습니다" in capsys.readouterr().out
    assert not (tmp_path / "github-output").exists()


def test_plan_rejects_a_valid_matrix_with_an_unknown_runner(tmp_path, monkeypatch, capsys):
    matrix_path = tmp_path / "matrix.json"
    matrix_path.write_text(json.dumps({"shards": [{"shard": "x", "kind": "not-a-runner"}]}))
    output_path = tmp_path / "github-output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output_path))

    assert swarm.plan_shards("", matrix_path) == 1
    assert "알 수 없는 샤드 종류" in capsys.readouterr().out
    assert not output_path.exists()


def test_load_shards_skips_malformed_json_and_keeps_valid_records(tmp_path, monkeypatch):
    artifacts = tmp_path / "artifacts"
    (artifacts / "shard-a.json").parent.mkdir(parents=True)
    (artifacts / "shard-a.json").write_text("not json")
    expected = _record("good")
    _write_json(artifacts / "shard-b.json", expected)
    monkeypatch.setattr(swarm, "OUT", tmp_path / "isolated-out")

    assert swarm.load_shards(artifacts) == [expected]


def test_load_shards_prefers_artifact_record_when_out_has_duplicate(tmp_path, monkeypatch):
    artifacts = tmp_path / "artifacts"
    out_dir = tmp_path / "out"
    artifact_record = _record("same", metrics={"source": "artifact"})
    out_record = _record("same", metrics={"source": "out"})
    _write_json(artifacts / "shard-z.json", artifact_record)
    _write_json(out_dir / "shard-a.json", out_record)
    monkeypatch.setattr(swarm, "OUT", out_dir)

    assert swarm.load_shards(artifacts) == [artifact_record]


def test_load_shards_uses_filename_stem_as_dedupe_key_without_mutating_record(tmp_path, monkeypatch):
    artifacts = tmp_path / "artifacts"
    payload = {"kind": "probe", "findings": []}
    _write_json(artifacts / "shard-fallback.json", payload)
    monkeypatch.setattr(swarm, "OUT", tmp_path / "isolated-out")

    assert swarm.load_shards(artifacts) == [payload]


def test_load_shards_returns_empty_for_missing_or_empty_sources(tmp_path, monkeypatch):
    out_dir = tmp_path / "isolated-out"
    out_dir.mkdir()
    monkeypatch.setattr(swarm, "OUT", out_dir)

    assert swarm.load_shards(tmp_path / "missing") == []
    assert swarm.load_shards(tmp_path / "empty-artifacts") == []


def test_build_ops_empty_envelope_and_non_error_findings_are_not_actionable():
    empty = swarm.build_ops([])
    only_non_errors = swarm.build_ops([
        _record(findings=[_finding("perf", severity="warn"), _finding("ui", severity="info")])
    ])

    assert empty["version"] == 1
    assert empty["source"] == "cockroach-swarm"
    assert empty["shards"] == 0 and empty["findings"] == 0 and empty["actions"] == []
    assert only_non_errors["findings"] == 2
    assert only_non_errors["actions"] == []


def test_build_ops_maps_all_areas_and_suppresses_only_quality_secret_findings():
    shards = [_record(findings=[
        _finding("ui", "ui-bug found"),
        _finding("a11y", "contrast low"),
        _finding("perf", "ttfb high"),
        _finding("probe", "health down"),
        _finding("quality", "ruff failed"),
        _finding("intel", "repo missing"),
        _finding("mystery", "fallback action"),
        _finding("quality", "비밀값 의심"),
        _finding("ui", "비밀 mention elsewhere"),
    ])]

    ops = swarm.build_ops(shards)
    by_kind = {action["kind"]: action for action in ops["actions"]}

    assert set(by_kind) == {"ui_polish", "stability_perf_audit", "fleet_deep_check", "gate_report"}
    assert len(by_kind["ui_polish"]["items"]) == 3
    assert all(item["item"] != "비밀값 의심" for action in ops["actions"] for item in action["items"])
    assert any(item["item"] == "비밀 mention elsewhere" for item in by_kind["ui_polish"]["items"])


def test_build_ops_limits_prompt_items_but_reports_full_count_and_sorts_title_tokens():
    findings = [_finding("ui", f"{token} issue-{index}", f"detail-{index}", "")
                for index, token in enumerate(["zeta", "beta", "alpha", "delta", "gamma", "beta", "eta", "theta", "iota"])]

    action = swarm.build_ops([_record(findings=findings)])["actions"][0]

    assert "결함 9건" in action["title"]
    assert "alpha, beta, delta, eta" in action["title"]
    assert len(action["items"]) == 8
    assert "iota issue-8" not in action["prompt"]
    assert action["severity"] == "error" and action["source"] == "cockroach-swarm"
    assert "- zeta issue-0: detail-0" in action["prompt"]
    assert " → " not in action["prompt"]


def test_now_finding_and_emit_write_machine_and_human_outputs(tmp_path, monkeypatch):
    monkeypatch.setattr(swarm, "OUT", tmp_path / "out")
    summary = tmp_path / "step-summary.md"
    summary.write_text("existing\n")
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    monkeypatch.setattr(swarm.time, "strftime", lambda *_args: "2026-12-15T01:00:00Z")

    item = swarm.finding("ui", "bad item", "x" * 700, "y" * 500, "error")
    rec = swarm.emit("demo", "ui", True, {"count": 1}, [item], note="sample note")

    assert swarm.now() == "2026-12-15T01:00:00Z"
    assert len(item["detail"]) == 600 and len(item["fix"]) == 400
    assert rec["finished"] == "2026-12-15T01:00:00Z"
    assert json.loads((tmp_path / "out" / "shard-demo.json").read_text()) == rec
    report = (tmp_path / "out" / "shard-demo.md").read_text()
    assert "sample note" in report and "**발견 1건** (오류 1 / 경고 0)" in report
    assert summary.read_text().startswith("existing\n### ⚠️ `demo` (ui)")


def test_new_context_builds_desktop_and_mobile_options():
    browser = _FakeBrowser()

    desktop = swarm.new_context(browser, "desktop")
    mobile = swarm.new_context(browser, "mobile")

    assert desktop is not mobile
    assert browser.context_options[0] == {
        "viewport": {"width": 1440, "height": 900},
        "locale": "ko-KR",
        "ignore_https_errors": True,
    }
    assert browser.context_options[1]["viewport"] == {"width": 390, "height": 844}
    assert browser.context_options[1]["is_mobile"] is True
    assert browser.context_options[1]["has_touch"] is True
    assert browser.context_options[1]["device_scale_factor"] == 2
    assert browser.context_options[1]["user_agent"] == swarm.MOBILE_UA


def test_visit_records_page_details_errors_and_optional_screenshot(tmp_path, monkeypatch):
    browser = _FakeBrowser([[
        {"ttfb": 20, "dcl": 30, "load": 40},
        {"overflow": 5, "culprits": ["div.wide"]},
    ]])
    clock = iter([10.0, 10.1, 10.25])
    monkeypatch.setattr(swarm.time, "monotonic", lambda: next(clock))
    screenshot = tmp_path / "shots" / "home.png"

    info = swarm.visit(browser, "home", "/", "desktop", screenshot=screenshot, settle_ms=80)

    assert info["status"] == 200 and info["marker_found"] is True
    assert info["nav"] == {"ttfb": 20, "dcl": 30, "load": 40}
    assert 95 <= info["dcl_ms"] <= 105 and 245 <= info["total_ms"] <= 255
    assert info["overflow"]["overflow"] == 5
    assert info["console_errors"] == ["console boom", "pageerror: page boom"]
    assert screenshot.read_bytes() == b"fake screenshot"
    assert browser.pages[0].waits == [80]
    assert browser.closed is False  # visit owns the context, not the browser


def test_page_visit_findings_short_circuits_errors_and_collects_status_marker_perf_console():
    error_result = swarm.page_visit_findings("home", {"error": "offline"}, "mobile")
    full_result = swarm.page_visit_findings("home", {
        "path": "/", "status": 503, "marker": "Jake", "marker_found": False,
        "load_ms": 4001, "console_errors": ["a", "b", "c", "d"],
    }, "mobile")

    assert len(error_result) == 1 and error_result[0]["severity"] == "error"
    assert len(full_result) == 4
    assert [finding["severity"] for finding in full_result] == ["error", "warn", "warn", "warn"]
    assert "4건" in full_result[-1]["item"]


def test_shard_ui_records_metrics_and_overflow_warning(tmp_path, monkeypatch):
    sync, browser = _fake_sync_playwright()
    monkeypatch.setattr(swarm, "_playwright", lambda: sync)
    monkeypatch.setattr(swarm, "OUT", tmp_path / "out")
    monkeypatch.setattr(swarm, "visit", lambda *_args, **_kwargs: {
        "url": "https://example.test/", "status": 200, "dcl_ms": 10, "load_ms": 11,
        "nav": {"ttfb": 1, "dcl": 2}, "title": "Test", "body_chars": 5,
        "marker": "Jake", "marker_found": True,
        "overflow": {"overflow": 12, "culprits": ["div.wide"]},
        "console_errors": [], "shot": "demo.png",
    })

    rec = swarm.shard_ui("demo", "/", "desktop")

    assert rec["ok"] is True
    assert rec["metrics"]["h_overflow_px"] == 12
    assert rec["findings"][0]["area"] == "a11y"
    assert browser.closed is True


def test_shard_ui_reports_playwright_setup_failure(tmp_path, monkeypatch):
    monkeypatch.setattr(swarm, "OUT", tmp_path / "out")
    monkeypatch.setattr(swarm, "_playwright", lambda: (_ for _ in ()).throw(ImportError("missing")))

    rec = swarm.shard_ui("missing-browser", "/", "desktop")

    assert rec["ok"] is False
    assert "playwright 없음" in rec["note"]


def test_browser_shards_cover_contrast_touch_and_horizontal_overflow_paths(tmp_path, monkeypatch):
    monkeypatch.setattr(swarm, "OUT", tmp_path / "out")
    contrast_specs = [
        {"nodes": 1, "min": 2.0, "worst": "tiny", "below45": 2, "below30": 1},
        {"error": "evaluate failed"},
        {"nodes": 2, "min": 4.0, "worst": "body", "below45": 1, "below30": 0},
        {"nodes": 3, "min": 5.1, "worst": "ok", "below45": 0, "below30": 0},
        {"nodes": 0, "min": None, "worst": "", "below45": 0, "below30": 0},
        {"nodes": 1, "min": 2.9, "worst": "small", "below45": 1, "below30": 1},
        {"nodes": 1, "min": 3.2, "worst": "middle", "below45": 1, "below30": 0},
        {"nodes": 1, "min": 4.6, "worst": "good", "below45": 0, "below30": 0},
    ]
    sync, _browser = _fake_sync_playwright(contrast_specs)
    monkeypatch.setattr(swarm, "_playwright", lambda: sync)
    contrast = swarm.shard_contrast("contrast")
    assert contrast["ok"] is True
    assert contrast["metrics"]["pages"] == 8
    assert contrast["metrics"]["measured"] == 6
    assert contrast["metrics"]["combos_below_aa"] == 4
    assert {finding["severity"] for finding in contrast["findings"]} == {"error", "warn"}

    touch_specs = [
        {"error": "page unavailable"},
        {"in_viewport": 2, "count": 5, "smallest": [{"tag": "button", "label": "Save", "w": 30, "h": 30}]},
        {"in_viewport": 0, "count": 1, "smallest": []},
        {"in_viewport": None, "count": 0, "smallest": []},
    ]
    sync, browser = _fake_sync_playwright(touch_specs)
    monkeypatch.setattr(swarm, "_playwright", lambda: sync)
    touch = swarm.shard_touch("touch")
    assert touch["ok"] is True
    assert touch["metrics"]["pages"] == 4
    assert touch["metrics"]["under_44px_in_viewport"] == 2
    assert len(touch["findings"]) == 2
    assert browser.context_options[0]["is_mobile"] is True

    hscroll_specs = [
        {"error": "evaluate failed"},
        {"overflow": 24, "scrollWidth": 414, "innerWidth": 390, "culprits": ["pre"]},
        {"overflow": 0, "scrollWidth": 390, "innerWidth": 390, "culprits": []},
        {"overflow": None, "scrollWidth": None, "innerWidth": None, "culprits": None},
    ]
    sync, _browser = _fake_sync_playwright(hscroll_specs)
    monkeypatch.setattr(swarm, "_playwright", lambda: sync)
    hscroll = swarm.shard_hscroll("hscroll", "mobile")
    assert hscroll["ok"] is True
    assert hscroll["metrics"]["worst_overflow_px"] == 24
    assert len(hscroll["findings"]) == 2


def test_shard_contrast_records_http_401_auth_gate_as_measured_finding(tmp_path, monkeypatch):
    """401 인증 관문은 '측정 불가'가 아니라 HTTP 401 결함으로 남고 잡은 초록으로 끝난다."""
    monkeypatch.setattr(swarm, "OUT", tmp_path / "out")
    blank = {"nodes": 0, "min": None, "worst": "", "below45": 0, "below30": 0}
    sync, _browser = _fake_sync_playwright([dict(blank) for _ in range(8)])
    monkeypatch.setattr(swarm, "_playwright", lambda: sync)
    monkeypatch.setattr(_FakePage, "goto", lambda self, *_a, **_k: SimpleNamespace(status=401))

    rec = swarm.shard_contrast("a11y-contrast")

    assert rec["ok"] is True
    assert rec["metrics"]["pages"] == 8
    assert rec["metrics"]["measured"] == 0
    assert rec["metrics"]["evaluated"] == 8
    errors = [f for f in rec["findings"] if f["severity"] == "error"]
    assert len(errors) == 8
    assert all("HTTP 401" in f["item"] for f in errors)


def test_shard_contrast_reports_blank_200_page_and_stays_unmeasured_when_every_page_errors(
        tmp_path, monkeypatch):
    """200 빈 본문은 경고로, 모든 페이지 평가 실패는 진짜 측정 실패(ok=False)로 남긴다."""
    monkeypatch.setattr(swarm, "OUT", tmp_path / "out")
    blank = {"nodes": 0, "min": None, "worst": "", "below45": 0, "below30": 0}
    sync, _browser = _fake_sync_playwright([dict(blank) for _ in range(8)])
    monkeypatch.setattr(swarm, "_playwright", lambda: sync)
    blank_rec = swarm.shard_contrast("contrast-blank")
    assert blank_rec["ok"] is True
    assert all(f["severity"] == "warn" and "본문 텍스트 없음" in f["item"]
               for f in blank_rec["findings"])

    sync, _browser = _fake_sync_playwright([{"error": "Timeout 45000ms exceeded"} for _ in range(8)])
    monkeypatch.setattr(swarm, "_playwright", lambda: sync)
    failed_rec = swarm.shard_contrast("contrast-down")
    assert failed_rec["ok"] is False
    assert failed_rec["metrics"]["evaluated"] == 0
    assert all(f["severity"] == "error" for f in failed_rec["findings"])


def test_shard_vitals_handles_errors_thresholds_and_empty_values(tmp_path, monkeypatch):
    monkeypatch.setattr(swarm, "OUT", tmp_path / "out")
    specs = [
        RuntimeError("no navigation"),
        {"fcp": 3000, "lcp": 3100, "cls": 0.2, "ttfb": 100},
        {"fcp": 100, "lcp": 200, "cls": 0.01, "ttfb": 50},
        {"fcp": 2600, "lcp": 100, "cls": 0.0, "ttfb": 30},
        {"fcp": 100, "lcp": 2800, "cls": 0.0, "ttfb": 30},
        {"fcp": 100, "lcp": 100, "cls": 0.11, "ttfb": 30},
        {"fcp": 100, "lcp": 100, "cls": 0.0, "ttfb": 30},
        {"fcp": 100, "lcp": 100, "cls": 0.0, "ttfb": 30},
    ]
    sync, browser = _fake_sync_playwright(specs)
    monkeypatch.setattr(swarm, "_playwright", lambda: sync)

    rec = swarm.shard_vitals("vitals")

    assert rec["ok"] is True
    assert rec["metrics"]["pages"] == 8
    assert rec["metrics"]["cls_max"] == 0.2
    assert any(finding["severity"] == "error" for finding in rec["findings"])
    assert any("FCP" in finding["item"] for finding in rec["findings"])
    assert any("LCP" in finding["item"] for finding in rec["findings"])
    assert any("CLS" in finding["item"] for finding in rec["findings"])
    assert all(page.init_scripts == [swarm.VITALS_INIT] for page in browser.pages)


def test_curl_phases_parses_samples_and_recovers_from_failed_processes(monkeypatch):
    results = iter([
        SimpleNamespace(returncode=0, stdout="200 0.01 0.02 0.03 0.04 0.05", stderr=""),
        SimpleNamespace(returncode=22, stdout="", stderr="curl failed"),
        TimeoutError("curl timeout"),
    ])

    def fake_run(*_args, **_kwargs):
        value = next(results)
        if isinstance(value, BaseException):
            raise value
        return value

    monkeypatch.setattr(swarm.subprocess, "run", fake_run)
    monkeypatch.setattr(swarm.time, "sleep", lambda *_args: None)

    samples = swarm.curl_phases("https://example.test", n=3)

    assert samples[0] == {"code": "200", "dns": 10, "connect": 20, "tls": 30, "ttfb": 40, "total": 50}
    assert samples[1] == {"code": "ERR", "error": "curl failed"}
    assert samples[2]["code"] == "ERR" and "TimeoutError" in samples[2]["error"]


def test_shard_ttfb_counts_total_partial_and_slow_probe_results(tmp_path, monkeypatch):
    monkeypatch.setattr(swarm, "OUT", tmp_path / "out")
    good = [{"code": "200", "ttfb": 2300, "total": 2400, "tls": 50} for _ in range(5)]
    partial = [{"code": "302", "ttfb": 100, "total": 120, "tls": 30}] + [
        {"code": "ERR", "error": "down"} for _ in range(4)
    ]
    offline = [{"code": "ERR", "error": "offline"} for _ in range(5)]
    responses = iter([good, partial, offline, good, good, good])
    monkeypatch.setattr(swarm, "curl_phases", lambda *_args, **_kwargs: next(responses))

    rec = swarm.shard_ttfb("latency")

    assert rec["ok"] is True
    assert rec["metrics"]["endpoints"] == len(swarm.PROBES)
    assert rec["metrics"]["ttfb_max_ms"] == 2300
    assert rec["findings"][0]["severity"] == "warn"
    assert any("간헐 실패" in finding["item"] for finding in rec["findings"])
    assert any("무응답" in finding["item"] for finding in rec["findings"])


def test_shard_ruff_reports_hard_style_and_syntax_results(tmp_path, monkeypatch):
    root = tmp_path / "repo"
    (root / "scripts").mkdir(parents=True)
    (root / "tests").mkdir()
    (root / "scripts" / "bad.py").write_text("def broken(:\n")
    (root / "tests" / "good.py").write_text("value = 1\n")
    monkeypatch.setattr(swarm, "ROOT", root)
    monkeypatch.setattr(swarm, "OUT", tmp_path / "out")
    results = iter([
        SimpleNamespace(returncode=1, stdout="scripts/a.py:1: F821 undefined", stderr=""),
        SimpleNamespace(returncode=1, stdout="Found 2 errors.", stderr=""),
        SimpleNamespace(returncode=0, stdout="2 F821", stderr=""),
    ])
    monkeypatch.setattr(swarm.subprocess, "run", lambda *_args, **_kwargs: next(results))

    rec = swarm.shard_ruff("ruff")

    assert rec["ok"] is True
    assert rec["metrics"]["hard_errors"] == 1
    assert rec["metrics"]["syntax_errors"] == 1
    assert rec["metrics"]["style_advisories"] == 2
    assert len(rec["findings"]) == 2


def test_shard_pytest_reports_test_failures_and_execution_exceptions(tmp_path, monkeypatch):
    monkeypatch.setattr(swarm, "ROOT", tmp_path)
    monkeypatch.setattr(swarm, "OUT", tmp_path / "out")
    results = iter([
        SimpleNamespace(returncode=1, stdout="2 failed, 5 passed, 1 error in 1.0s", stderr=""),
        TimeoutError("pytest timed out"),
    ])

    def fake_run(*_args, **_kwargs):
        value = next(results)
        if isinstance(value, BaseException):
            raise value
        return value

    monkeypatch.setattr(swarm.subprocess, "run", fake_run)
    failed = swarm.shard_pytest("pytest-failed")
    timeout = swarm.shard_pytest("pytest-timeout")

    assert failed["ok"] is True  # rc=1 still means tests ran and failures were measured
    assert failed["metrics"]["passed"] == 5
    assert failed["metrics"]["failed"] == 2
    assert failed["metrics"]["errors"] == 1
    assert failed["findings"][0]["severity"] == "error"
    assert timeout["ok"] is False and timeout["metrics"]["rc"] == 127
    assert "TimeoutError" in timeout["findings"][0]["detail"]


def test_shard_secrets_scans_synthetic_files_and_skips_binary_or_large_files(tmp_path, monkeypatch):
    root = tmp_path / "repo"
    paths = [
        "src/secrets.py", ".env", "private.pem", "asset.png", "large.txt",
        ".github/workflows/ci.yml",
    ]
    for relative in paths:
        target = root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("clean")
    (root / "src" / "secrets.py").write_text(
        'token = "ghp_' + "A" * 30 + '"\n'
        'password = "' + "B" * 24 + '"\n'
        'note = "example API_KEY=' + "C" * 24 + '"\n'
    )
    # Assemble synthetic data at runtime so this test source has no literal PEM header.
    header = "-----BEGIN RSA " + "PRIVATE KEY-----"
    (root / "private.pem").write_text(header + "\n")
    (root / ".github" / "workflows" / "ci.yml").write_text("token: ${{ secrets.API_KEY }}\n")
    (root / "large.txt").write_text("x" * 2_000_001)
    monkeypatch.setattr(swarm, "ROOT", root)
    monkeypatch.setattr(swarm, "OUT", tmp_path / "out")
    stdout = "\0".join(paths) + "\0"
    monkeypatch.setattr(swarm.subprocess, "run", lambda *_args, **_kwargs: SimpleNamespace(
        returncode=0, stdout=stdout, stderr=""
    ))

    rec = swarm.shard_secrets("secrets")

    assert rec["ok"] is True
    assert rec["metrics"]["files_scanned"] == 4
    assert rec["metrics"]["hard"] == 1  # the header-only private.pem is no longer a hard hit; it stays in risky_paths
    assert rec["metrics"]["soft"] == 2
    assert rec["metrics"]["risky_paths"] == 2
    assert rec["metrics"]["secret_refs_in_workflows"] == 1
    assert {finding["severity"] for finding in rec["findings"]} == {"error", "warn"}
    assert rec["findings"][-1]["item"] == "비밀 파일 추적됨"


def test_tracked_fixture_source_is_clean_but_pem_body_is_an_error(tmp_path, monkeypatch):
    rel = "tests/test_swarm_coverage.py"
    source = tmp_path / rel
    source.parent.mkdir()
    source.write_bytes(Path(__file__).read_bytes())
    monkeypatch.setattr(swarm, "ROOT", tmp_path)
    monkeypatch.setattr(swarm, "OUT", tmp_path / "out")
    monkeypatch.setattr(swarm.subprocess, "run", lambda *a, **kw: SimpleNamespace(
        returncode=0, stdout=rel + "\0", stderr=""))
    assert swarm.shard_secrets("source")["metrics"]["hard"] == 0
    header = "-----BEGIN RSA " + "PRIVATE KEY-----"
    source.write_text(header + "\n" + "QUJD" * 16 + "\n-----END RSA PRIVATE KEY-----\n")
    result = swarm.shard_secrets("body")
    assert result["metrics"]["hard"] == 1
    assert result["findings"][0]["severity"] == "error"


def test_pem_header_with_short_wrapped_body_is_still_an_error(tmp_path, monkeypatch):
    rel = "key.pem.txt"
    header = "-----BEGIN RSA " + "PRIVATE KEY-----"
    body = "\n".join(["QUJDREVGR0hJSg=="] * 3)  # 16-char wrapped lines, 48 total
    (tmp_path / rel).write_text(header + "\n" + body + "\n-----END RSA PRIVATE KEY-----\n")
    monkeypatch.setattr(swarm, "ROOT", tmp_path)
    monkeypatch.setattr(swarm, "OUT", tmp_path / "out")
    monkeypatch.setattr(swarm.subprocess, "run", lambda *a, **kw: SimpleNamespace(
        returncode=0, stdout=rel + "\0", stderr=""))
    result = swarm.shard_secrets("wrapped")
    assert result["metrics"]["hard"] == 1
    assert result["findings"][0]["severity"] == "error"


def test_shard_secrets_returns_measured_failure_when_git_ls_files_raises(tmp_path, monkeypatch):
    monkeypatch.setattr(swarm, "ROOT", tmp_path)
    monkeypatch.setattr(swarm, "OUT", tmp_path / "out")
    monkeypatch.setattr(swarm.subprocess, "run", lambda *_args, **_kwargs: (_ for _ in ()).throw(
        TimeoutError("git timeout")
    ))

    rec = swarm.shard_secrets("git-failed")

    assert rec["ok"] is False
    assert "git ls-files 실패" in rec["note"]


def test_gh_search_retries_unauthorized_token_anonymously(monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", "unit-test-token")
    calls = []

    def fake_urlopen(request, timeout):
        calls.append((request, timeout))
        if len(calls) == 1:
            raise urllib.error.HTTPError(request.full_url, 401, "unauthorized", {}, io.BytesIO(b"bad token"))
        return _FakeResponse(200, b'{"items": []}')

    monkeypatch.setattr(swarm.urllib.request, "urlopen", fake_urlopen)

    result = swarm.gh_search("topic:agents", per_page=3)

    assert result == {"ok": True, "status": 200, "auth": False, "data": {"items": []}}
    assert len(calls) == 2
    assert calls[0][0].get_header("Authorization") == "Bearer unit-test-token"
    assert calls[1][1] == 30


def test_gh_search_does_not_retry_non_auth_http_errors(monkeypatch):
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    monkeypatch.delenv("GH_TOKEN", raising=False)
    calls = []

    def fake_urlopen(request, timeout):
        calls.append(request)
        raise urllib.error.HTTPError(request.full_url, 503, "unavailable", {}, io.BytesIO(b"busy"))

    monkeypatch.setattr(swarm.urllib.request, "urlopen", fake_urlopen)

    result = swarm.gh_search("query")

    assert result["ok"] is False and result["status"] == 503
    assert "HTTP 503" in result["error"]
    assert len(calls) == 1


def test_shard_intel_merges_duplicate_repositories_and_saves_artifacts(tmp_path, monkeypatch):
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    monkeypatch.setattr(swarm, "OUT", out_dir)
    monkeypatch.setattr(swarm.time, "sleep", lambda *_args: None)
    repo_a = {
        "full_name": "acme/agent", "html_url": "https://github.com/acme/agent",
        "stargazers_count": 100, "forks_count": 10, "pushed_at": "2099-01-01T00:00:00Z",
        "topics": ["agents", "mcp"], "license": {"spdx_id": "MIT"}, "description": "Agent framework",
    }
    repo_b = {
        "full_name": "acme/ui", "html_url": "https://github.com/acme/ui",
        "stargazers_count": 50, "forks_count": 5, "pushed_at": "2099-02-01T00:00:00Z",
        "topics": ["agents"], "license": None, "description": "Dashboard components",
    }
    responses = iter([
        {"ok": True, "data": {"items": [repo_a, repo_b]}},
        {"ok": True, "data": {"items": [dict(repo_a, stargazers_count=999)]}},
        {"ok": False, "status": 500, "error": "unavailable"},
        {"ok": False, "status": 500, "error": "unavailable"},
        {"ok": False, "status": 500, "error": "unavailable"},
    ])
    monkeypatch.setattr(swarm, "gh_search", lambda *_args, **_kwargs: next(responses))

    rec = swarm.shard_intel("intel", "ai")
    document = json.loads((out_dir / "intel-ai.json").read_text())
    markdown = (out_dir / "intel-ai.md").read_text()

    assert rec["ok"] is True
    assert rec["metrics"]["repos"] == 2 and rec["metrics"]["errors"] == 3
    assert document["topic_freq"] == {"agents": 2, "mcp": 1}
    assert document["licenses"] == {"MIT": 1, "none": 1}
    merged = next(repo for repo in document["repos"] if repo["repo"] == "acme/agent")
    assert merged["stars"] == 100 and len(merged["queries"]) == 2
    assert "## 실패한 질의" in markdown


def test_shard_intel_marks_all_failed_queries_as_error(tmp_path, monkeypatch):
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    monkeypatch.setattr(swarm, "OUT", out_dir)
    monkeypatch.setattr(swarm.time, "sleep", lambda *_args: None)
    monkeypatch.setattr(swarm, "gh_search", lambda *_args, **_kwargs: {
        "ok": False, "status": 403, "error": "rate limited"
    })

    rec = swarm.shard_intel("intel-failed", "ui")

    assert rec["ok"] is False
    assert rec["metrics"]["queries"] == 0 and rec["metrics"]["errors"] == 5
    assert rec["findings"][0]["severity"] == "error"
    assert "전부 실패" in rec["findings"][0]["item"]


def test_shard_probe_handles_success_bad_shapes_http_errors_and_latencies(tmp_path, monkeypatch):
    monkeypatch.setattr(swarm, "OUT", tmp_path / "out")
    calls = []

    def fake_urlopen(request, timeout):
        calls.append((request.full_url, timeout))
        url = request.full_url
        if url.endswith("/"):
            return _FakeResponse(200, b"Jake home")
        if url.endswith("/models/workers"):
            return _FakeResponse(200, b"Worker dashboard")
        if url.endswith("/mc/"):
            raise urllib.error.HTTPError(url, 404, "missing", {}, io.BytesIO(b"no"))
        if url.endswith("/models/api/conv/health"):
            return _FakeResponse(200, b"invalid json")
        if url.endswith("/models/api/unattended"):
            raise urllib.error.HTTPError(url, 500, "server error", {}, io.BytesIO(b"bad"))
        return _FakeResponse(200, b'{"pool": 1}')

    monkeypatch.setattr(swarm.urllib.request, "urlopen", fake_urlopen)
    rec = swarm.shard_probe("probe")

    assert rec["ok"] is True and len(calls) == len(swarm.PROBES)
    assert rec["metrics"]["endpoints"] == 6 and rec["metrics"]["up"] == "3/6"
    assert rec["metrics"]["latency_min_ms"] is not None
    assert any(finding["severity"] == "error" for finding in rec["findings"])
    assert any("형식 불일치" in finding["detail"] for finding in rec["findings"])


def test_shard_probe_handles_transport_failures_without_successful_latency_samples(tmp_path, monkeypatch):
    monkeypatch.setattr(swarm, "OUT", tmp_path / "out")
    monkeypatch.setattr(swarm.urllib.request, "urlopen", lambda *_args, **_kwargs: (_ for _ in ()).throw(
        OSError("network down")
    ))

    rec = swarm.shard_probe("probe-offline")

    assert rec["ok"] is True  # the probes were measured even though every endpoint failed
    assert rec["metrics"]["up"] == "0/6"
    assert rec["metrics"]["latency_min_ms"] is None
    assert len(rec["findings"]) == 6
    assert all(finding["severity"] == "error" for finding in rec["findings"])


def test_aggregate_empty_artifacts_returns_one_without_reports(tmp_path, monkeypatch, capsys):
    out_dir = tmp_path / "out"
    monkeypatch.setattr(swarm, "OUT", out_dir)
    monkeypatch.setattr(swarm, "ROOT", tmp_path / "repo")

    assert swarm.aggregate(tmp_path / "artifacts", publish=False) == 1
    assert "샤드 결과가 없습니다" in capsys.readouterr().out
    assert not (out_dir / "swarm-summary.json").exists()
    assert not (out_dir / "swarm-report.md").exists()


def test_aggregate_writes_summary_report_ops_and_step_summary_without_subprocess(tmp_path, monkeypatch):
    root = tmp_path / "repo"
    artifacts = tmp_path / "artifacts"
    out_dir = tmp_path / "out"
    root.mkdir()
    _write_json(artifacts / "shard-ui.json", _record("ui", "ui", True, [
        _finding("ui", "layout issue", "overflow detected", "fix width", "error"),
        _finding("ui", "minor issue", "small issue", severity="warn"),
    ], {"load_ms": 4000}))
    _write_json(artifacts / "shard-probe.json", _record("probe", "probe", False, [
        _finding("probe", "health down", "HTTP 500", "restore endpoint", "error"),
        _finding("probe", "slow", "response delayed", severity="warn"),
    ]))
    monkeypatch.setattr(swarm, "ROOT", root)
    monkeypatch.setattr(swarm, "OUT", out_dir)
    monkeypatch.setattr(swarm.time, "strftime", lambda fmt, *_args: (
        "20261215-0100" if "%Y%m%d" in fmt else "2026-12-15 01:00 UTC"
    ))
    summary_path = tmp_path / "step-summary.md"
    summary_path.write_text("prior summary\n")
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary_path))
    monkeypatch.setattr(swarm.subprocess, "run", lambda *_args, **_kwargs: pytest.fail(
        "publish=False must not invoke subprocesses"
    ))

    assert swarm.aggregate(artifacts, publish=False) == 0
    summary = json.loads((out_dir / "swarm-summary.json").read_text())
    report = (out_dir / "swarm-report.md").read_text()
    ops = json.loads((root / "govern" / "ops-requests" / "20261215-0100.json").read_text())

    assert summary["shards"] == 2 and summary["ok"] == 1
    assert summary["failed_shards"] == ["probe"]
    assert summary["errors"] == 2 and summary["warnings"] == 2
    assert summary["kinds"] == {"probe": 1, "ui": 1}
    assert summary["ops_actions"] == ["fleet_deep_check", "ui_polish"]
    assert ops["shards"] == 2 and ops["findings"] == 4
    assert "| `probe` | probe | ⛔ |" in report
    assert "## 오류" in report and "## 경고" in report
    assert summary_path.read_text().startswith("prior summary\n# 🪳 병렬 스웜 보고")


def test_aggregate_counts_unknown_severity_as_detail_only(tmp_path, monkeypatch):
    artifacts = tmp_path / "artifacts"
    monkeypatch.setattr(swarm, "OUT", tmp_path / "out")
    monkeypatch.setattr(swarm, "ROOT", tmp_path / "repo")
    _write_json(artifacts / "shard-info.json", _record(
        "info", "custom", True, [_finding("ui", "diagnostic", "extra", severity="info")]
    ))

    assert swarm.aggregate(artifacts, publish=False) == 0
    summary = json.loads((tmp_path / "out" / "swarm-summary.json").read_text())

    assert summary["errors"] == 0 and summary["warnings"] == 0
    assert summary["detail"][0]["findings"][0]["severity"] == "info"


def test_aggregate_merges_intel_artifacts_into_timestamped_documents(tmp_path, monkeypatch):
    root = tmp_path / "repo"
    artifacts = tmp_path / "artifacts"
    monkeypatch.setattr(swarm, "ROOT", root)
    monkeypatch.setattr(swarm, "OUT", tmp_path / "out")
    monkeypatch.setattr(swarm.time, "strftime", lambda fmt, *_args: (
        "20261215-0130" if "%Y%m%d" in fmt else "2026-12-15 01:30 UTC"
    ))
    _write_json(artifacts / "shard-intel.json", _record("intel", "intel"))
    (artifacts / "intel-ai.md").write_text("# offline intel\n\nUseful finding.\n")

    assert swarm.aggregate(artifacts, publish=False) == 0

    dated = root / "docs" / "swarm-intel" / "20261215-0130.md"
    latest = root / "docs" / "swarm-intel" / "latest.md"
    assert dated.read_text() == latest.read_text()
    assert "offline intel" in latest.read_text()


def test_aggregate_publish_skips_when_matching_open_pr_exists(tmp_path, monkeypatch):
    root = tmp_path / "repo"
    artifacts = tmp_path / "artifacts"
    monkeypatch.setattr(swarm, "ROOT", root)
    monkeypatch.setattr(swarm, "OUT", tmp_path / "out")
    monkeypatch.setattr(swarm.time, "strftime", lambda fmt, *_args: (
        "20261215-0200" if "%Y%m%d" in fmt else "2026-12-15 02:00 UTC"
    ))
    _write_json(artifacts / "shard-ui.json", _record("ui", "ui", True, [
        _finding("ui", "button issue", "bad size")
    ]))
    commands = []

    def fake_run(command, **_kwargs):
        commands.append(command)
        output = "swarm/old-branch\n" if command[:3] == ["gh", "pr", "list"] else ""
        return SimpleNamespace(returncode=0, stdout=output, stderr="")

    monkeypatch.setattr(swarm.subprocess, "run", fake_run)

    assert swarm.aggregate(artifacts, publish=True) == 0
    assert any(command[:3] == ["gh", "pr", "list"] for command in commands)
    assert not any(command[:2] == ["git", "checkout"] for command in commands)


def test_aggregate_publish_runs_mocked_git_and_pr_commands(tmp_path, monkeypatch):
    root = tmp_path / "repo"
    artifacts = tmp_path / "artifacts"
    out_dir = tmp_path / "out"
    root.mkdir()
    monkeypatch.setattr(swarm, "ROOT", root)
    monkeypatch.setattr(swarm, "OUT", out_dir)
    monkeypatch.setattr(swarm.time, "strftime", lambda fmt, *_args: (
        "20261215-0230" if "%Y%m%d" in fmt else "2026-12-15 02:30 UTC"
    ))
    monkeypatch.setenv("PR_LABEL", "test-label")
    _write_json(artifacts / "shard-probe.json", _record("probe", "probe", True, [
        _finding("probe", "health issue", "offline", "restore")
    ]))
    commands = []

    def fake_run(command, **_kwargs):
        commands.append(command)
        if command[:3] == ["gh", "pr", "create"]:
            return SimpleNamespace(returncode=0, stdout="https://github.com/example/repo/pull/1\n", stderr="")
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(swarm.subprocess, "run", fake_run)

    assert swarm.aggregate(artifacts, publish=True) == 0
    assert ["git", "checkout", "-b", "swarm/20261215-0230"] in commands
    assert any(command[:2] == ["git", "push"] for command in commands)
    assert any(command[:3] == ["gh", "pr", "create"] for command in commands)
    assert (out_dir / "swarm-pr-body.md").exists()


def test_aggregate_returns_success_when_label_creation_fails_but_continues(tmp_path, monkeypatch):
    root = tmp_path / "repo"
    artifacts = tmp_path / "artifacts"
    monkeypatch.setattr(swarm, "ROOT", root)
    monkeypatch.setattr(swarm, "OUT", tmp_path / "out")
    monkeypatch.setattr(swarm.time, "strftime", lambda fmt, *_args: (
        "20261215-0300" if "%Y%m%d" in fmt else "2026-12-15 03:00 UTC"
    ))
    _write_json(artifacts / "shard-ui.json", _record("ui", "ui", True, [
        _finding("ui", "alignment issue", "misaligned")
    ]))
    commands = []

    def fake_run(command, **_kwargs):
        commands.append(command)
        failed_label = command[:3] == ["gh", "label", "create"]
        return SimpleNamespace(returncode=1 if failed_label else 0, stdout="",
                               stderr="label unavailable" if failed_label else "")

    monkeypatch.setattr(swarm.subprocess, "run", fake_run)

    assert swarm.aggregate(artifacts, publish=True) == 0
    assert any(command[:3] == ["gh", "pr", "create"] for command in commands)


def test_main_routes_plan_arguments_and_normalizes_publish_false(monkeypatch, tmp_path):
    observed = {}
    monkeypatch.setattr(swarm, "plan_shards", lambda lanes, matrix: observed.update(
        {"lanes": lanes, "matrix": matrix}
    ) or 0)
    monkeypatch.setattr(swarm.sys, "argv", ["swarm.py", "plan", "--lanes", "ui", "--matrix", "m.json"])

    assert swarm.main() == 0
    assert observed == {"lanes": "ui", "matrix": Path("m.json")}

    aggregate_call = {}
    monkeypatch.setattr(swarm, "aggregate", lambda artifacts, publish: aggregate_call.update(
        {"artifacts": artifacts, "publish": publish}
    ) or 0)
    monkeypatch.setenv("PUBLISH", "No")
    monkeypatch.setattr(swarm.sys, "argv", ["swarm.py", "aggregate", "--artifacts", "custom"])

    assert swarm.main() == 0
    assert aggregate_call == {"artifacts": Path("custom"), "publish": False}


# ── Jake-Worker-Fleet 자동 추가: t9-mask-short (2026-12-14T22:36:28Z)
def test_mask_short_values_collapse_to_ellipsis():
    # 8자 이하(빈 문자열·공백만 포함)는 전부 "…" 하나로 가려진다
    for value in ["", " ", "   ", "a", "abcd", "abcdefgh"]:
        assert swarm.mask(value) == "…"


def test_mask_whitespace_is_stripped_before_length_check():
    # strip 후 길이가 8 이하이면 원문 길이와 무관하게 "…"
    assert swarm.mask("  abcdefgh  ") == "…"
    assert swarm.mask("\tabcdefg\n") == "…"
    # strip 후 9자면 마스킹 + 길이 표기로 전환된다
    assert swarm.mask("  abcdefghi  ") == "abcd…(9자)"


def test_mask_long_values_keep_prefix_and_length_hint():
    assert swarm.mask("abcdefghij") == "abcd…(10자)"
    assert swarm.mask("0123456789abcdef") == "0123…(16자)"


# ── Jake-Worker-Fleet 자동 추가: t9-mask-short (2026-12-14T22:34:46Z)
def test_mask_short_value():
    assert swarm.mask("1234567") == "…"


def test_mask_exact_eight_chars():
    assert swarm.mask("12345678") == "…"



# ── T9: PEM header fixtures are not leaked keys; a real key body still is ──────────────────
PEM_HEADER = "-----BEGIN " + "RSA PRIVATE KEY" + "-----"
PEM_FOOTER = "-----END " + "RSA PRIVATE KEY" + "-----"
PEM_BODY = "MIIEowIBAAKCAQEA" + "x7Q2" * 20  # 96 base64 characters


def _scan(tmp_path, monkeypatch, files):
    root = tmp_path / "repo"
    for relative, text in files.items():
        target = root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text)
    monkeypatch.setattr(swarm, "ROOT", root)
    monkeypatch.setattr(swarm, "OUT", tmp_path / "out")
    stdout = "\0".join(files) + "\0"
    monkeypatch.setattr(swarm.subprocess, "run", lambda *_a, **_k: SimpleNamespace(
        returncode=0, stdout=stdout, stderr=""))
    return swarm.shard_secrets("secrets")


def test_pem_header_inside_a_test_fixture_line_is_not_a_hard_secret(tmp_path, monkeypatch):
    source = 'def test_x(root):\n    (root / "k.pem").write_text("' + PEM_HEADER + '\\n")\n    assert True\n'
    rec = _scan(tmp_path, monkeypatch, {"tests/test_fixture.py": source})
    assert rec["metrics"]["hard"] == 0 and rec["findings"] == []


def test_header_only_pem_file_stays_flagged_by_its_path_not_as_a_key(tmp_path, monkeypatch):
    rec = _scan(tmp_path, monkeypatch, {"private.pem": PEM_HEADER + "\n"})
    assert rec["metrics"]["hard"] == 0 and rec["metrics"]["risky_paths"] == 1
    assert [f["item"] for f in rec["findings"]] == ["비밀 파일 추적됨"]


def test_pem_with_a_base64_body_is_still_a_hard_secret(tmp_path, monkeypatch):
    text = PEM_HEADER + "\n" + PEM_BODY[:64] + "\n" + PEM_BODY[64:] + "\n" + PEM_FOOTER + "\n"
    rec = _scan(tmp_path, monkeypatch, {"config/key.txt": text})
    assert rec["metrics"]["hard"] == 1
    assert rec["findings"][0]["severity"] == "error" and "private-key" in rec["findings"][0]["detail"]


def test_encrypted_pem_with_header_lines_before_the_body_is_still_found(tmp_path, monkeypatch):
    text = (PEM_HEADER + "\nProc-Type: 4,ENCRYPTED\nDEK-Info: AES-128-CBC,0123456789ABCDEF\n\n"
            + PEM_BODY + "\n" + PEM_FOOTER + "\n")
    assert _scan(tmp_path, monkeypatch, {"k.txt": text})["metrics"]["hard"] == 1


def test_one_line_escaped_pem_with_a_body_is_still_found(tmp_path, monkeypatch):
    text = 'KEY = "' + PEM_HEADER + "\\n" + PEM_BODY + "\\n" + PEM_FOOTER + '"\n'
    assert _scan(tmp_path, monkeypatch, {"src/settings.py": text})["metrics"]["hard"] == 1


def test_header_directly_followed_by_the_footer_is_not_a_key(tmp_path, monkeypatch):
    text = PEM_HEADER + "\n" + PEM_FOOTER + "\n"
    assert _scan(tmp_path, monkeypatch, {"docs/example.txt": text})["metrics"]["hard"] == 0


def test_header_followed_by_prose_or_at_the_end_of_a_file_is_not_a_key(tmp_path, monkeypatch):
    files = {"docs/a.md": "Keys start with " + PEM_HEADER + " and then base64 lines.\nNext paragraph here.\n",
             "docs/b.md": "last line mentions " + PEM_HEADER}
    assert _scan(tmp_path, monkeypatch, files)["metrics"]["hard"] == 0


def test_body_further_than_four_lines_after_the_header_is_not_attributed_to_it(tmp_path, monkeypatch):
    text = PEM_HEADER + "\na\nb\nc\nd\n" + PEM_BODY + "\n"
    assert _scan(tmp_path, monkeypatch, {"x.txt": text})["metrics"]["hard"] == 0


def test_other_hard_secrets_are_unaffected_by_the_pem_rule(tmp_path, monkeypatch):
    files = {"a.py": 'token = "ghp_' + "A" * 30 + '"\n', "b.md": PEM_HEADER + "\n"}
    rec = _scan(tmp_path, monkeypatch, files)
    assert rec["metrics"]["hard"] == 1 and "github-token" in rec["findings"][0]["detail"]


def test_pem_header_only_helper_boundaries():
    lines = [PEM_HEADER, "x" * 39, "y" * 40]
    assert swarm._pem_header_only(lines, 0, len(PEM_HEADER)) is False  # a 40-character run counts as a body
    assert swarm._pem_header_only(lines[:2], 0, len(PEM_HEADER)) is True  # 39 characters does not
    assert swarm._pem_header_only([PEM_HEADER], 0, len(PEM_HEADER)) is True
    assert swarm._pem_header_only([PEM_HEADER + PEM_BODY], 0, len(PEM_HEADER)) is False


@pytest.mark.parametrize("key_type", ["RSA", "EC", "OPENSSH", ""])
def test_private_key_header_fixture_without_body_is_not_hard_secret(tmp_path, monkeypatch, key_type):
    label = (key_type + " ") if key_type else ""
    header = "-----BEGIN " + label + "PRIVATE KEY-----"
    source = (
        "# test fixture: header-only sample, no key material\n"
        + 'PEM_HEADER = "' + header + '"\n'
        + "assert PEM_HEADER.startswith('-----BEGIN')\n"
    )
    rec = _scan(tmp_path, monkeypatch, {"tests/test_key_fixture.py": source})
    assert rec["metrics"]["hard"] == 0
    assert not any(f["severity"] == "error" for f in rec["findings"])


def test_real_pem_body_in_tests_directory_is_still_a_hard_secret(tmp_path, monkeypatch):
    text = PEM_HEADER + "\\n" + PEM_BODY + "\\n" + PEM_FOOTER + "\\n"
    rec = _scan(tmp_path, monkeypatch, {"tests/fixtures/real_key_sample.txt": text})
    assert rec["metrics"]["hard"] == 1
    assert rec["findings"][0]["severity"] == "error"
