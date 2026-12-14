"""T2 · swarm·aggregate 경로 보강 테스트.

실패·오류 경로만 모았다. 네트워크·브라우저·gh·git 은 전부 가짜로 바꾸므로
이 파일은 오프라인에서도 같은 결과를 낸다. 대상 함수:

  swarm:            load_shards · failure_text/classify_failure · shard_probe
                    shard_secrets · shard_intel · curl_phases/shard_ttfb
                    shard 계열 브라우저 실패 · main(CLI)
  agent_aggregate:  find/find_in · run · server_post · restore_worktree
                    _prune_empty_dirs · suite_command · safe_files
                    open_pr/open_ops_pr 게이트 · main
"""
from __future__ import annotations

import io
import json
import pathlib
import sys
import types
import urllib.error
from pathlib import Path

import pytest

import agent_aggregate as agg
import swarm


# ────────────────────────────── 공통 도구 ──────────────────────────────
@pytest.fixture
def out_dir(tmp_path, monkeypatch):
    """swarm.OUT 을 임시 폴더로. emit() 이 저장소 밖에 쓰지 않게 한다."""
    out = tmp_path / "out"
    out.mkdir()
    monkeypatch.setattr(swarm, "OUT", out)
    return out


@pytest.fixture
def repo_root(tmp_path, monkeypatch):
    """swarm.ROOT 를 임시 저장소로 바꾼다 (git ls-files 를 부르지 않게)."""
    root = tmp_path / "repo"
    root.mkdir()
    monkeypatch.setattr(swarm, "ROOT", root)
    return root


class _FakeArtifacts:
    """exists() 는 참, rglob() 은 깨진 tar 처럼 OSError 를 내는 가짜 아티팩트."""

    def __init__(self, explode_in="rglob"):
        self.explode_in = explode_in

    def exists(self):
        return True

    def rglob(self, _pattern):
        raise OSError("corrupted artifact archive")


class _FakeOut:
    """glob() 이 OSError 를 내는 가짜 OUT."""

    def glob(self, _pattern):
        raise OSError("unreadable output dir")

    def mkdir(self, *_a, **_k):
        return None


class _Resp:
    """urllib 응답 흉내 — 컨텍스트 매니저 + read()."""

    def __init__(self, status=200, body=""):
        self.status = status
        self._body = body.encode()

    def read(self, _n=None):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False


def _shard_file(folder: Path, name: str, payload) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    path.write_text(payload if isinstance(payload, str) else json.dumps(payload))
    return path


# ────────────────────────────── load_shards ──────────────────────────────
def test_load_shards_survives_oserror_while_scanning_artifacts(tmp_path, out_dir):
    """아티팩트 폴더 스캔이 OSError 를 내도 OUT 의 샤드는 그대로 읽는다."""
    _shard_file(out_dir, "shard-ok.json", {"shard": "ok", "findings": []})
    got = swarm.load_shards(_FakeArtifacts())
    assert [r["shard"] for r in got] == ["ok"]


def test_load_shards_survives_oserror_while_scanning_out(tmp_path, monkeypatch):
    """OUT 스캔이 OSError 를 내도 아티팩트 샤드는 잃지 않는다."""
    artifacts = tmp_path / "artifacts"
    _shard_file(artifacts, "shard-a.json", {"shard": "a", "findings": []})
    monkeypatch.setattr(swarm, "OUT", _FakeOut())
    got = swarm.load_shards(artifacts)
    assert [r["shard"] for r in got] == ["a"]


def test_load_shards_counts_duplicate_even_when_resolve_raises(tmp_path, out_dir, monkeypatch):
    """같은 이름의 샤드 두 장: resolve() 가 OSError 여도 중복으로 기록하고 한 장만 쓴다."""
    artifacts = tmp_path / "artifacts"
    _shard_file(artifacts, "shard-one.json", {"shard": "same", "findings": []})
    _shard_file(artifacts / "nested", "shard-two.json", {"shard": "same", "findings": []})

    def boom(self, *_a, **_k):
        raise OSError("cannot resolve")

    monkeypatch.setattr(pathlib.Path, "resolve", boom)
    skipped: list = []
    got = swarm.load_shards(artifacts, skipped)
    assert len(got) == 1
    assert got[0]["shard"] == "same"
    assert any(str(s["reason"]).startswith("duplicate shard 'same'") for s in skipped)


def test_failure_text_reads_metrics_error_and_ignores_non_dict_findings():
    """findings 안의 문자열·None 은 건너뛰고 metrics.error 는 근거로 읽는다."""
    rec = {"note": "", "findings": ["문자열 결함", None, 3],
           "metrics": {"error": "Timeout 30000ms exceeded"}}
    assert "timeout" in swarm.failure_text(rec)
    assert swarm.classify_failure(rec) == "timeout"


def test_failure_text_uses_status_metric_when_note_is_missing():
    """note 가 없어도 metrics.status 503 은 네트워크 실패로 분류한다."""
    assert swarm.classify_failure({"metrics": {"status": "HTTP 503"}}) == "network"


# ────────────────────────────── 브라우저 없음 ──────────────────────────────
def test_shard_ui_without_playwright_reports_unmeasured(out_dir, monkeypatch):
    """playwright 가 없으면 예외 대신 ok=False + 사유를 남긴다."""
    def no_playwright():
        raise ImportError("No module named 'playwright'")

    monkeypatch.setattr(swarm, "_playwright", no_playwright)
    rec = swarm.shard_ui("ui-nopw", "/", "desktop")
    assert rec["ok"] is False
    assert "playwright" in rec["note"]
    assert (out_dir / "shard-ui-nopw.json").is_file()


@pytest.mark.parametrize("call", [
    lambda: swarm.shard_contrast("c"),
    lambda: swarm.shard_touch("t"),
    lambda: swarm.shard_hscroll("h", "mobile"),
    lambda: swarm.shard_vitals("v"),
])
def test_browser_shards_report_launch_failure(out_dir, monkeypatch, call):
    """브라우저 실행 자체가 실패해도 샤드는 죽지 않고 ok=False 로 결론을 남긴다."""
    def broken():
        raise RuntimeError("chromium launch failed")

    monkeypatch.setattr(swarm, "_playwright", broken)
    rec = call()
    assert rec["ok"] is False
    assert rec["note"].startswith("브라우저 실패")


def test_curl_phases_marks_failed_samples_and_parses_good_ones(monkeypatch):
    """curl 성공은 ms 로 환산하고, 실패는 ERR + 사유로 남긴다."""
    good = types.SimpleNamespace(returncode=0, stdout="200 0.010 0.020 0.050 0.300 0.400", stderr="")
    bad = types.SimpleNamespace(returncode=6, stdout="", stderr="curl: (6) could not resolve host")
    monkeypatch.setattr(swarm.subprocess, "run", lambda *a, **k: good)
    monkeypatch.setattr(swarm.time, "sleep", lambda *_a: None)
    samples = swarm.curl_phases("http://example.invalid", n=2)
    assert [s["code"] for s in samples] == ["200", "200"]
    assert samples[0]["ttfb"] == 300 and samples[0]["total"] == 400
    monkeypatch.setattr(swarm.subprocess, "run", lambda *a, **k: bad)
    failed = swarm.curl_phases("http://example.invalid", n=1)
    assert failed[0]["code"] == "ERR" and "resolve" in failed[0]["error"]


def test_shard_ttfb_without_any_response_records_errors(out_dir, monkeypatch):
    """모든 표본이 ERR 이면 표면마다 오류 결함을 남긴다."""
    monkeypatch.setattr(swarm, "curl_phases",
                        lambda _url, n=5: [{"code": "ERR", "error": "down"} for _ in range(n)])
    rec = swarm.shard_ttfb("ttfb-down")
    assert rec["metrics"]["up_of"] == "0/30"
    assert sum(1 for f in rec["findings"] if f["severity"] == "error") == len(swarm.PROBES)


# ────────────────────────────── probe·secrets·intel ──────────────────────────────
def test_shard_probe_counts_every_endpoint_down(out_dir, monkeypatch):
    """네트워크가 막혀도 6개 표면을 모두 세고 up=0/6 으로 남긴다."""
    def offline(_req, *_a, **_k):
        raise urllib.error.URLError("network unreachable")

    monkeypatch.setattr(swarm.urllib.request, "urlopen", offline)
    rec = swarm.shard_probe("probe-offline")
    assert rec["metrics"]["up"] == f"0/{len(swarm.PROBES)}"
    assert rec["metrics"]["latency_median_ms"] is None


def test_shard_probe_flags_a_slow_but_healthy_endpoint(out_dir, monkeypatch):
    """응답은 정상인데 예산을 넘기면 ok 는 유지하고 perf 경고를 붙인다."""
    body = '{"pool": 1, "text": "Jake Worker LIVE"}'
    monkeypatch.setattr(swarm.urllib.request, "urlopen",
                        lambda _req, *_a, **_k: _Resp(200, body))
    monkeypatch.setattr(swarm, "TOTAL_BUDGET_MS", -1)
    rec = swarm.shard_probe("probe-slow")
    assert rec["metrics"]["up"] == f"{len(swarm.PROBES)}/{len(swarm.PROBES)}"
    assert any(f["area"] == "perf" for f in rec["findings"])


def test_shard_secrets_reports_git_failure_as_unmeasured(out_dir, repo_root, monkeypatch):
    """git ls-files 가 실패하면 추측하지 않고 ok=False + 사유를 남긴다."""
    def boom(*_a, **_k):
        raise OSError("git is not installed")

    monkeypatch.setattr(swarm.subprocess, "run", boom)
    rec = swarm.shard_secrets("secrets-nogit")
    assert rec["ok"] is False
    assert rec["note"].startswith("git ls-files 실패")


def test_shard_secrets_flags_tracked_env_key_and_workflow_refs(out_dir, repo_root, monkeypatch):
    """추적된 .env, 하드코딩 키, 워크플로 시크릿 참조를 한 번에 구조화한다."""
    token = "ghp_" + "A" * 36
    (repo_root / ".env").write_text("")
    (repo_root / "app.py").write_text(f'TOKEN = "{token}"\n')
    wf = repo_root / ".github" / "workflows"
    wf.mkdir(parents=True)
    (wf / "ci.yml").write_text("run: echo ${{ secrets.FOO_TOKEN }}\n")
    listed = types.SimpleNamespace(returncode=0, stderr="",
                                   stdout=".env\0app.py\0.github/workflows/ci.yml\0")
    monkeypatch.setattr(swarm.subprocess, "run", lambda *a, **k: listed)

    rec = swarm.shard_secrets("secrets-real")
    items = [f["item"] for f in rec["findings"]]
    assert "비밀 파일 추적됨" in items
    assert rec["metrics"]["hard"] >= 1
    assert rec["metrics"]["secret_refs_in_workflows"] == 1
    assert rec["metrics"]["risky_paths"] == 1
    serialized = json.dumps(rec, ensure_ascii=False)
    assert token not in serialized           # 원문은 어디에도 남기지 않는다
    assert "…" in serialized                 # 마스킹된 값만 남는다


def test_shard_intel_marks_all_queries_failed(out_dir, monkeypatch):
    """검색이 전부 실패하면 인텔 샤드는 ok=False + 오류 결함 한 건으로 끝난다."""
    monkeypatch.setattr(swarm, "gh_search",
                        lambda _q, per_page=8: {"ok": False, "status": 0, "error": "URLError: down"})
    monkeypatch.setattr(swarm.time, "sleep", lambda *_a: None)
    rec = swarm.shard_intel("intel-down", "ai")
    assert rec["ok"] is False
    assert any("GitHub 검색 전부 실패" in f["item"] for f in rec["findings"])
    assert (out_dir / "intel-ai.json").is_file()


# ────────────────────────────── gh_search ──────────────────────────────
def test_gh_search_retries_without_token_after_401(monkeypatch):
    """토큰이 거부(401)되면 익명으로 한 번 더 시도하고 상태를 남긴다."""
    monkeypatch.setenv("GITHUB_TOKEN", "fake-token")
    calls = []

    def unauthorised(req, *_a, **_k):
        calls.append(req)
        raise urllib.error.HTTPError("https://api.github.com", 401, "Unauthorized", None,
                                     io.BytesIO(b'{"message": "bad credentials"}'))

    monkeypatch.setattr(swarm.urllib.request, "urlopen", unauthorised)
    res = swarm.gh_search("topic:llm-agents")
    assert res["ok"] is False and res["status"] == 401
    assert "bad credentials" in res["error"]
    assert len(calls) == 2


def test_gh_search_stops_after_a_server_error(monkeypatch):
    """500 은 토큰 문제가 아니므로 재시도하지 않는다."""
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    monkeypatch.delenv("GH_TOKEN", raising=False)
    calls = []

    def broken(req, *_a, **_k):
        calls.append(req)
        raise urllib.error.HTTPError("https://api.github.com", 500, "boom", None, None)

    monkeypatch.setattr(swarm.urllib.request, "urlopen", broken)
    res = swarm.gh_search("topic:llm-agents")
    assert res["status"] == 500 and len(calls) == 1


# ────────────────────────────── main(CLI) ──────────────────────────────
def test_main_plan_writes_matrix_to_github_output(tmp_path, monkeypatch):
    matrix = tmp_path / "matrix.json"
    matrix.write_text(json.dumps({"shards": [{"shard": "ui-a", "kind": "ui"},
                                             {"shard": "ruff-a", "kind": "ruff"}]}))
    output = tmp_path / "github_output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    monkeypatch.setattr(sys, "argv", ["swarm.py", "plan", "--lanes", "ruff", "--matrix", str(matrix)])
    assert swarm.main() == 0
    written = output.read_text()
    assert "count=1" in written and "names=ruff-a" in written


def test_main_aggregate_without_shards_returns_1(tmp_path, monkeypatch):
    monkeypatch.setattr(swarm, "OUT", tmp_path / "out")
    monkeypatch.setattr(sys, "argv", ["swarm.py", "aggregate", "--artifacts", str(tmp_path / "none")])
    assert swarm.main() == 1


@pytest.mark.parametrize("ok, expected", [(True, 0), (False, 1)])
def test_main_shard_maps_ok_to_exit_code(monkeypatch, ok, expected):
    monkeypatch.setattr(swarm, "SHARD_RUNNERS", {"probe": lambda _a: {"ok": ok}})
    monkeypatch.setattr(sys, "argv",
                        ["swarm.py", "shard", "--shard", "s", "--kind", "probe"])
    assert swarm.main() == expected


# ────────────────────────────── agent_aggregate: 찾기 ──────────────────────────────
def test_find_returns_none_when_artifact_glob_raises(monkeypatch):
    monkeypatch.setattr(agg, "ART", _FakeOut())
    assert agg.find("ui-report.json") is None


def test_find_in_returns_none_when_artifact_is_a_file(tmp_path, monkeypatch):
    monkeypatch.setattr(agg, "ART", tmp_path)
    (tmp_path / "ui-desktop").write_text("not a directory")
    assert agg.find_in("ui-desktop", "ui-report.json") is None


def test_run_merges_env_and_keeps_scripts_on_pythonpath():
    script = "import os; print(os.environ['T2_FLAG']); print(os.environ['PYTHONPATH'])"
    r = agg.run([sys.executable, "-c", script], env={"T2_FLAG": "on"})
    assert r["rc"] == 0
    lines = r["out"].split()
    assert "on" in lines
    assert any("scripts" in part for part in lines)


# ────────────────────────────── agent_aggregate: server_post ──────────────────────────────
def test_server_post_returns_body_on_success(monkeypatch):
    monkeypatch.setattr(agg.urllib.request, "urlopen",
                        lambda _req, timeout=90: _Resp(200, '{"score": 97, "passed": true}'))
    res = agg.server_post("/ext-mcp/qa", {"x": 1})
    assert res["ok"] is True and res["status"] == 200
    assert res["body"] == {"score": 97, "passed": True}


def test_server_post_reads_json_error_body_without_echoing_the_token(monkeypatch):
    monkeypatch.setattr(agg, "TOKEN", "t2-placeholder-token")

    def failing(_req, timeout=90):
        raise urllib.error.HTTPError("/ext-mcp/qa", 500, "boom", None,
                                     io.BytesIO(b'{"reason": "gate down"}'))

    monkeypatch.setattr(agg.urllib.request, "urlopen", failing)
    res = agg.server_post("/ext-mcp/qa", {})
    assert res["ok"] is False and res["status"] == 500
    assert res["body"] == {"reason": "gate down"}
    assert "t2-placeholder-token" not in json.dumps(res)


def test_server_post_survives_non_json_error_body(monkeypatch):
    def failing(_req, timeout=90):
        raise urllib.error.HTTPError("/models/api/tasks", 502, "bad gateway", None,
                                     io.BytesIO(b"<html>502</html>"))

    monkeypatch.setattr(agg.urllib.request, "urlopen", failing)
    res = agg.server_post("/models/api/tasks", {})
    assert res["ok"] is False and res["body"] == {} and res["status"] == 502


def test_server_post_reports_network_failure(monkeypatch):
    def offline(_req, timeout=90):
        raise urllib.error.URLError("network unreachable")

    monkeypatch.setattr(agg.urllib.request, "urlopen", offline)
    res = agg.server_post("/ext-mcp/qa", {})
    assert res["ok"] is False and res["status"] == 0
    assert res["error"].startswith("URLError")


# ────────────────────────────── agent_aggregate: worktree ──────────────────────────────
def test_restore_worktree_keeps_leftover_when_unlink_fails(tmp_path, monkeypatch):
    """지울 수 없는 경로(디렉터리)는 leftover 로 남겨 조용히 삼키지 않는다."""
    root = tmp_path / "repo"
    (root / "docs" / "ghost.py").mkdir(parents=True)
    monkeypatch.setattr(agg, "ROOT", root)
    monkeypatch.setattr(agg.subprocess, "run",
                        lambda *_a, **_k: types.SimpleNamespace(returncode=1, stdout="", stderr=""))
    result = agg.restore_worktree(["docs/ghost.py"])
    assert result["restored"] == []
    assert result["leftover"] == ["docs/ghost.py"]


def test_prune_empty_dirs_removes_created_tree_and_keeps_root(tmp_path):
    root = tmp_path / "repo"
    start = root / "docs" / "swarm-intel" / "failures"
    start.mkdir(parents=True)
    agg._prune_empty_dirs(start, stop=root)
    assert root.is_dir()
    assert not (root / "docs").exists()


def test_prune_empty_dirs_stops_at_a_non_empty_parent(tmp_path):
    root = tmp_path / "repo"
    keep = root / "docs"
    start = keep / "empty" / "leaf"
    start.mkdir(parents=True)
    (keep / "keep.md").write_text("내용")
    agg._prune_empty_dirs(start, stop=root)
    assert keep.is_dir() and (keep / "keep.md").is_file()
    assert not (keep / "empty").exists()


def test_suite_command_narrows_itself_inside_pytest(monkeypatch):
    monkeypatch.setenv("PYTEST_CURRENT_TEST", "tests/test_x.py::test_y (call)")
    narrow = agg.suite_command()
    assert "tests/test_model_rate_limit.py" in narrow
    assert "--ignore=tests/test_e2e.py" not in narrow
    monkeypatch.delenv("PYTEST_CURRENT_TEST")
    assert agg.suite_command() == agg.SUITE


# ────────────────────────────── agent_aggregate: PR 게이트 ──────────────────────────────
def test_safe_files_drops_junk_empty_and_outside_paths():
    patch = {"files": [
        "not-a-dict",
        {"path": None, "content": "x"},
        {"path": "tests/empty.py", "content": "   "},
        {"path": "scripts/../.github/workflows/ci.yml", "content": "x"},
        {"path": "/etc/passwd", "content": "x"},
        {"path": "tests/ok.py", "content": "def test_ok():\n    assert True\n"},
    ]}
    assert [f["path"] for f in agg.safe_files(patch)] == ["tests/ok.py"]
    assert agg.safe_files("not-a-patch") == []


def test_open_pr_refuses_when_no_file_may_be_published():
    res = agg.open_pr({"files": [{"path": "../escape.py", "content": "x"}]}, [])
    assert res["ok"] is False
    assert "may be published" in res["error"]


def test_open_pr_skips_when_an_agent_pr_is_already_open(monkeypatch):
    monkeypatch.setattr(agg, "safe_files",
                        lambda _p: [{"path": "tests/ok.py", "content": "x"}])
    monkeypatch.setattr(agg, "run",
                        lambda *_a, **_k: {"rc": 0, "out": "agent/auto-20260101-0000\n", "ms": 0})
    res = agg.open_pr({"files": []}, [])
    assert res["ok"] is False and res["skipped"].startswith("an agent pull request")


def test_open_ops_pr_skips_when_a_govern_pr_is_open(monkeypatch):
    monkeypatch.setattr(agg, "run",
                        lambda *_a, **_k: {"rc": 0, "out": "agent/audit-20260101-0000\n", "ms": 0})
    res = agg.open_ops_pr({"median": 60, "actions": [{"kind": "ui_polish"}]})
    assert res["ok"] is False and "already open" in res["skipped"]


# ────────────────────────────── agent_aggregate: main ──────────────────────────────
def test_main_without_artifacts_writes_reports_and_publishes_nothing(tmp_path, monkeypatch):
    """입력이 비어 있어도 리포트 3종을 남기고, PR·큐는 사유와 함께 건너뛴다."""
    out = tmp_path / "out"
    art = tmp_path / "artifacts"
    art.mkdir()
    monkeypatch.setattr(agg, "OUT", out)
    monkeypatch.setattr(agg, "ART", art)
    monkeypatch.setattr(agg, "TOKEN", "")
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)

    agg.main()  # 정상 종료 — 종료 코드 대신 리포트 파일이 결과다

    report = json.loads((out / "final-report.json").read_text())
    assert report["governor"]["verdict"] == "degraded"
    assert report["regression"]["ok"] is False
    assert report["publish"]["skipped"] == "no validated patch this run"
    assert report["matilda"]["skipped"] == "secrets.EXT_MCP_TOKEN is not set"
    # 부분 측정이라 감사는 건너뛰고, 리포트에는 빈 감사 필드만 남는다
    assert report["audit"]["median"] is None
    assert report["audit"]["error"] is None
    assert (out / "governor-report.json").is_file()
    assert "# 자동 코딩 + UI 에이전트 리포트" in (out / "final-report.md").read_text()
