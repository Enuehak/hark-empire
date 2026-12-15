"""Offline boundary tests for the department runners: shared command runner, ops, ui, research, swarm.

No network. Real subprocesses are limited to short local shell commands.
"""
import importlib
import json
import shlex
import subprocess
import sys
import time
from types import SimpleNamespace

import common
import ops
import pytest
import swarm
import ui

TOKEN = "tok" + "en-value-1234567890"


# ---------------------------------------------------------------- common.run_command

def test_timeout_kills_the_whole_process_group_and_returns_promptly():
    started = time.monotonic()
    rc, out = common.run_command("sleep 30 & sleep 30; wait", timeout=1)
    assert rc == 124 and out == "timeout after 1s"
    assert time.monotonic() - started < 10  # the old runner waited for the orphaned child


def test_missing_program_is_rc_127_not_an_exception():
    rc, out = common.run_command(["definitely-not-a-real-program-xyz"])
    assert rc == 127 and out


def test_output_keeps_stdout_then_stderr_and_the_exit_code():
    rc, out = common.run_command("echo out; echo err 1>&2; exit 3")
    assert rc == 3 and out == "out\nerr\n"


def test_token_is_redacted_from_command_output(monkeypatch):
    monkeypatch.setenv("EMPIRE_PAT", TOKEN)
    rc, out = common.run_command(f"echo fatal: unable to access https://x-access-token:{TOKEN}@github.com/a/b")
    assert rc == 0 and TOKEN not in out and "x-access-token:***@" in out


def test_redact_ignores_empty_secrets_and_accepts_an_explicit_list(monkeypatch):
    monkeypatch.delenv("EMPIRE_PAT", raising=False)
    assert common.redact("plain text") == "plain text"
    assert common.redact("a-b-c", secrets=["", "b"]) == "a-***-c"


def test_stop_group_ends_a_shell_and_its_child_and_accepts_none():
    common.stop_group(None)
    proc = subprocess.Popen("sleep 30 & echo $!; wait", shell=True, start_new_session=True,
                            stdout=subprocess.PIPE, text=True)
    child = int(proc.stdout.readline())
    common.stop_group(proc)
    assert proc.poll() is not None
    for _ in range(50):  # the child is reaped by init shortly after the kill
        if subprocess.run(["kill", "-0", str(child)], check=False, capture_output=True).returncode:
            break
        time.sleep(0.1)
    else:
        pytest.fail("child process survived stop_group")
    common.stop_group(proc)  # a second call on a dead process is harmless


# ---------------------------------------------------------------- ops

def test_pip_audit_json_is_read_even_with_the_stderr_summary_appended():
    out = '{"dependencies": [{"name": "a", "vulns": [{"id": "X"}]}, {"name": "b", "vulns": []}]}\nFound 1 known vulnerability\n'
    assert ops.parse_pip_audit(out) == {"vulns": 1, "packages": 2, "parsed": True}
    assert ops.parse_pip_audit("No known vulnerabilities found")["parsed"] is False
    assert ops.parse_pip_audit(None)["parsed"] is False


def test_npm_audit_json_is_read_with_leading_and_trailing_noise():
    body = '{"metadata": {"vulnerabilities": {"high": 2, "total": 2}}}'
    assert ops.parse_npm_audit("npm warn old lockfile\n" + body + "\nnpm notice done\n") == {
        "counts": {"high": 2, "total": 2}, "parsed": True}
    assert ops.parse_npm_audit("npm error network")["parsed"] is False


def test_ops_sh_writes_a_redacted_log(tmp_path, monkeypatch):
    monkeypatch.setenv("EMPIRE_PAT", TOKEN)
    monkeypatch.setattr(ops, "LOGS", tmp_path)
    rc, _seconds, out = ops.sh(f"echo clone https://x-access-token:{TOKEN}@github.com/a/b; exit 2", log="clone.log")
    assert rc == 2 and TOKEN not in out
    assert TOKEN not in (tmp_path / "clone.log").read_text()


@pytest.mark.parametrize("target", ["https://example.test/a'; touch pwned; echo '", "https://example.test/$(id)"])
def test_http_check_passes_the_url_as_one_shell_word(monkeypatch, target):
    commands = []
    monkeypatch.setattr(ops, "sh", lambda cmd, **_kw: commands.append(cmd) or (1, 0, ""))
    monkeypatch.setattr(ops.time, "sleep", lambda *_a: None)
    monkeypatch.setattr(ops.socket, "create_connection", lambda *_a, **_k: (_ for _ in ()).throw(OSError("offline")))
    result = ops.http_check(target, n=1)
    assert result["codes"] == ["ERR"] and result["up"] == 0
    assert shlex.split(commands[0])[-1] == target


def test_repo_scan_quotes_the_branch_and_url(monkeypatch):
    commands = []
    monkeypatch.delenv("EMPIRE_PAT", raising=False)
    monkeypatch.setattr(ops, "sh", lambda cmd, **_kw: commands.append(cmd) or (1, 0, ""))
    result = ops.repo_scan("https://github.com/one/app#main; touch pwned")
    assert "error" in result
    words = shlex.split(commands[0])
    assert words[:4] == ["git", "clone", "-b", "main; touch pwned"]
    assert words[4] == "https://github.com/one/app"


# ---------------------------------------------------------------- ui

def test_package_scripts_survives_broken_or_odd_package_json(tmp_path):
    pkg = tmp_path / "package.json"
    assert ui.package_scripts(pkg) == {}  # missing file
    for text in ("{not json", "[]", '{"scripts": ["build"]}', '{"scripts": null}', "{}"):
        pkg.write_text(text)
        assert ui.package_scripts(pkg) == {}
    pkg.write_text('{"scripts": {"build": "vite build"}}')
    assert ui.package_scripts(pkg) == {"build": "vite build"}


def test_serve_starts_its_own_group_so_the_server_child_is_stopped_too():
    srv = ui.serve("sleep 30 & wait")
    try:
        assert subprocess.run(["ps", "-o", "pgid=", "-p", str(srv.pid)], check=False, capture_output=True,
                              text=True).stdout.strip() == str(srv.pid)
    finally:
        common.stop_group(srv)
    assert srv.poll() is not None


def test_shoot_runs_shot_py_by_absolute_path_with_this_interpreter(monkeypatch, tmp_path):
    calls = []
    fake = SimpleNamespace(chromium=SimpleNamespace(executable_path="/chromium"))

    class Manager:
        def __enter__(self):
            return fake

        def __exit__(self, *_a):
            return False

    monkeypatch.setattr(ui, "sync_playwright", Manager)
    monkeypatch.setattr(ui, "PATHS", ["/"])
    monkeypatch.setattr(ui, "SHOTS", tmp_path)
    monkeypatch.setattr(ui, "LH", tmp_path)
    monkeypatch.setattr(ui, "sh", lambda cmd, **_kw: calls.append(cmd) or (0, 0.1, ""))
    monkeypatch.chdir(tmp_path)  # a different working directory must not break the path
    pages = ui.shoot("http://127.0.0.1:1", "t")
    assert calls[0][0] == sys.executable
    assert calls[0][1] == str(ui.pathlib.Path(ui.__file__).with_name("shot.py"))
    assert pages[0]["lighthouse"] == {}


# ---------------------------------------------------------------- research

@pytest.fixture
def research(monkeypatch):
    """Import research with stand-ins for requests/bs4: neither is installed in the test CI set."""
    def offline(*_a, **_k):
        raise AssertionError("network call during import or a pure helper")

    monkeypatch.setitem(sys.modules, "requests", SimpleNamespace(
        get=offline, post=offline, RequestException=OSError))
    monkeypatch.setitem(sys.modules, "bs4", SimpleNamespace(BeautifulSoup=offline))
    sys.modules.pop("research", None)
    module = importlib.import_module("research")
    yield module
    sys.modules.pop("research", None)


def test_importing_research_does_not_search_the_web(research):
    assert callable(research.main)


@pytest.mark.parametrize("target,ok", [
    ("https://example.com/a", True), ("http://8.8.8.8/", True),
    ("http://localhost:8080/", False), ("http://127.0.0.1/", False), ("http://169.254.169.254/latest/meta-data", False),
    ("http://10.0.0.5/", False), ("http://192.168.1.1/", False), ("http://[::1]/", False),
    ("http://db.internal/", False), ("file:///etc/passwd", False), ("ftp://example.com/x", False),
    ("javascript:alert(1)", False), ("", False), (None, False), ("http://", False),
])
def test_public_url_refuses_local_and_non_http_targets(research, target, ok):
    assert research.public_url(target) is ok


def test_read_capped_stops_at_the_limit(research):
    served = []

    def chunks(_size):
        for _ in range(100):
            served.append(1)
            yield b"ab" * 500

    text = research.read_capped(SimpleNamespace(iter_content=chunks, encoding=None), limit=2500)
    assert len(text) == 2500 and len(served) == 3
    whole = research.read_capped(SimpleNamespace(iter_content=lambda _s: [("한글".encode())], encoding="utf-8"))
    assert whole == "한글"


@pytest.mark.parametrize("status,ctype,error", [
    (200, "text/html; charset=utf-8", None), (200, "", None), (200, "application/xhtml+xml", None),
    (404, "text/html", "HTTP 404"), (503, "text/html", "HTTP 503"),
    (200, "application/pdf", "unsupported content type"), (200, "image/png", "unsupported content type"),
])
def test_checked_rejects_error_pages_and_binary_bodies(research, status, ctype, error):
    response = SimpleNamespace(status_code=status, headers={"content-type": ctype})
    if error is None:
        assert research.checked(response) is response
    else:
        with pytest.raises(ValueError, match=error):
            research.checked(response)


def test_summarize_of_empty_text_gives_no_blank_bullets(research):
    assert research.summarize("", "query words") == []
    assert research.summarize("short. tiny.", "query") == ["short.", "tiny."]


def test_search_challenge_status_is_an_error_not_zero_results(research, monkeypatch):
    monkeypatch.setattr(research.requests, "post", lambda *_a, **_k: SimpleNamespace(status_code=202, text=""))
    with pytest.raises(ValueError, match="search HTTP 202"):
        research.ddg("anything")


# ---------------------------------------------------------------- swarm

def test_emit_tolerates_odd_metrics_and_an_unwritable_step_summary(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(swarm, "OUT", tmp_path / "out")
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(tmp_path))  # a directory: open() fails
    rec = swarm.emit("s1", "probe", True, {"when": {1, 2}.__class__, "path": tmp_path}, [])
    saved = json.loads((tmp_path / "out" / "shard-s1.json").read_text())
    assert saved["ok"] is True and saved["metrics"]["path"] == str(tmp_path)
    assert rec["shard"] == "s1" and "shard summary not written" in capsys.readouterr().out
    assert swarm.emit("s2", "probe", False, None, [])["metrics"] == {}
    assert swarm.emit("s3", "probe", False, ["not", "a", "dict"], [])["metrics"] == {}


def test_a_crashing_shard_still_leaves_a_failed_record(tmp_path, monkeypatch):
    monkeypatch.setattr(swarm, "OUT", tmp_path)
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    monkeypatch.setitem(swarm.SHARD_RUNNERS, "probe", lambda _a: (_ for _ in ()).throw(RuntimeError("boom")))
    monkeypatch.setattr(swarm.sys, "argv", ["swarm.py", "shard", "--shard", "x1", "--kind", "probe"])
    assert swarm.main() == 1
    saved = json.loads((tmp_path / "shard-x1.json").read_text())
    assert saved["ok"] is False and saved["kind"] == "probe"
    assert saved["note"] == "shard crashed: RuntimeError: boom"


def test_publish_reports_failure_when_git_or_gh_cannot_run(tmp_path, monkeypatch, capsys):
    root = tmp_path / "repo"
    root.mkdir()
    monkeypatch.setattr(swarm, "ROOT", root)
    monkeypatch.setattr(swarm, "OUT", tmp_path / "out")
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    artifacts = tmp_path / "artifacts"
    artifacts.mkdir()
    (artifacts / "shard-probe.json").write_text(json.dumps({
        "shard": "probe", "kind": "probe", "ok": True, "metrics": {}, "note": "",
        "findings": [{"area": "probe", "item": "health issue", "detail": "offline", "fix": "restore",
                      "severity": "error"}]}))
    commands = []

    def fake_run(command, **_kwargs):
        commands.append(command)
        if command[0] == "gh":
            raise FileNotFoundError("gh")
        if command[:2] == ["git", "checkout"]:
            raise subprocess.TimeoutExpired(command, 300)
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(swarm.subprocess, "run", fake_run)
    assert swarm.aggregate(artifacts, publish=True) == 1
    assert commands[-1][:2] == ["git", "checkout"]
    assert "TimeoutExpired" in capsys.readouterr().out


# ---------------------------------------------------------------- cycle 7: per-target isolation

def _run_ops_main(monkeypatch, targets, **patches):
    reports = []
    monkeypatch.setattr(ops, "TARGETS", targets)
    monkeypatch.setattr(ops, "finish", lambda _dept, _title, md, data: reports.append((md, data)))
    for name, value in patches.items():
        monkeypatch.setattr(ops, name, value)
    with pytest.raises(SystemExit) as exc:
        ops.main()
    return exc.value.code, reports[0]


def test_one_crashing_http_check_keeps_the_other_targets_and_fails_the_run(monkeypatch):
    def check(url):
        if "bad" in url:
            raise RuntimeError("resolver exploded")
        return {"url": url, "codes": ["200"], "up": 1, "n": 1}

    code, (md, data) = _run_ops_main(monkeypatch, ["http://bad.test", "http://good.test"], http_check=check)
    assert code == 1
    assert data[0]["crashed"] is True and data[0]["error"] == "RuntimeError: resolver exploded"
    assert data[1]["up"] == 1
    assert "- ERROR: RuntimeError: resolver exploded" in md and "## HTTP: http://good.test" in md


def test_a_crashing_repo_scan_is_reported_and_fails_the_run(monkeypatch):
    def scan(_target):
        raise PermissionError("unreadable tree")

    code, (md, data) = _run_ops_main(monkeypatch, ["self"], repo_scan=scan)
    assert code == 1 and data[0]["target"] == "self" and data[0]["crashed"] is True
    assert any("PermissionError: unreadable tree" in line for line in md)


def test_healthy_targets_still_exit_zero(monkeypatch):
    code, (_md, data) = _run_ops_main(monkeypatch, ["http://good.test"],
                                      http_check=lambda url: {"url": url, "codes": ["200"], "up": 1, "n": 1})
    assert code == 0 and "crashed" not in data[0]


def test_wait_up_treats_an_http_error_as_a_running_server(monkeypatch):
    calls = []

    def refuse(url, timeout):
        calls.append(url)
        raise ui.urllib.error.HTTPError(url, 404, "Not Found", {}, None)

    monkeypatch.setattr(ui.urllib.request, "urlopen", refuse)
    monkeypatch.setattr(ui.time, "sleep", lambda _s: pytest.fail("must not wait once the server answers"))
    assert ui.wait_up("http://127.0.0.1:4173") is True and len(calls) == 1


def test_wait_up_gives_up_after_the_budget_when_nothing_listens(monkeypatch):
    naps = []
    monkeypatch.setattr(ui.urllib.request, "urlopen",
                        lambda *_a, **_k: (_ for _ in ()).throw(ConnectionRefusedError("refused")))
    monkeypatch.setattr(ui.time, "sleep", naps.append)
    assert ui.wait_up("http://127.0.0.1:4173", secs=3) is False and naps == [1, 1, 1]


def test_clone_dir_differs_for_same_named_repos_and_branches():
    names = {ui.clone_dir(t) for t in (
        "https://github.com/one/app", "https://github.com/two/app",
        "https://github.com/one/app#dev", "https://github.com/one/app.git")}
    assert len(names) == 4
    assert all(ui.re.fullmatch(r"[A-Za-z0-9_]+-[0-9a-f]{8}", name) for name in names)
    assert ui.clone_dir("https://github.com/one/app") == ui.clone_dir("https://github.com/one/app")
    assert ui.clone_dir("https://github.com/one/my app; rm -rf x#b").startswith("my_app_rm_rf_x-")


def test_safe_shoot_turns_a_browser_failure_into_an_error_string(monkeypatch):
    monkeypatch.setattr(ui, "shoot", lambda _b, _t: (_ for _ in ()).throw(RuntimeError("Executable doesn't exist")))
    assert ui.safe_shoot("http://x", "t") == ([], "RuntimeError: Executable doesn't exist")
    monkeypatch.setattr(ui, "shoot", lambda _b, _t: [{"url": "http://x/"}])
    assert ui.safe_shoot("http://x", "t") == ([{"url": "http://x/"}], "")


# ---------------------------------------------------------------- cycle 9: swarm intel and plan

def test_intel_items_drops_unusable_rows_and_fills_null_fields():
    good = {"full_name": "a/b", "html_url": "https://github.com/a/b", "stargazers_count": 5, "forks_count": 1,
            "pushed_at": "2026-12-01T00:00:00Z", "topics": ["ai"], "license": {"spdx_id": "MIT"}, "description": "d"}
    nulls = {"full_name": "c/d", "html_url": "https://github.com/c/d", "stargazers_count": None, "forks_count": "9",
             "pushed_at": None, "topics": None, "license": "MIT", "description": None}
    rows = swarm.intel_items({"items": [good, nulls, None, "x", {"full_name": "", "html_url": "u"},
                                        {"full_name": "e/f"}, {"html_url": "u"}]})
    assert [r["full_name"] for r in rows] == ["a/b", "c/d"]
    assert rows[0] == good
    assert rows[1] == {"full_name": "c/d", "html_url": "https://github.com/c/d", "stargazers_count": 0,
                       "forks_count": 0, "pushed_at": "", "topics": [], "license": None, "description": ""}
    assert nulls["pushed_at"] is None  # input is not modified
    for bad in (None, [], "text", {"items": None}, {"items": {"a": 1}}, {"message": "rate limited"}):
        assert swarm.intel_items(bad) == []


def test_shard_intel_survives_malformed_search_results(tmp_path, monkeypatch):
    monkeypatch.setattr(swarm, "OUT", tmp_path)
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    monkeypatch.setattr(swarm.time, "sleep", lambda *_a: None)
    monkeypatch.setattr(swarm, "INTEL_QUERIES", {"ai": [("q1", "x {recent}"), ("q2", "y {recent}"), ("q3", "z {recent}")]})
    answers = iter([
        {"ok": True, "status": 200, "data": ["not", "a", "dict"]},
        {"ok": True, "status": 200, "data": {"items": [
            {"full_name": "a/b", "html_url": "https://github.com/a/b", "stargazers_count": None,
             "forks_count": None, "pushed_at": None, "topics": None, "license": None, "description": None},
            {"full_name": "c/d", "html_url": "https://github.com/c/d", "stargazers_count": 7, "forks_count": 0,
             "pushed_at": "2999-01-01T00:00:00Z", "topics": ["ai"], "license": {"spdx_id": "MIT"}, "description": "x"},
            {"name": "no full_name"}]}},
        {"ok": True, "status": 200},
    ])
    monkeypatch.setattr(swarm, "gh_search", lambda _q: next(answers))
    rec = swarm.shard_intel("intel-ai", "ai")
    assert rec["ok"] is True
    assert rec["metrics"]["repos"] == 2 and rec["metrics"]["active_120d"] == 1
    assert rec["metrics"]["top"] == "c/d, a/b"
    saved = json.loads((tmp_path / "intel-ai.json").read_text())
    assert [q["returned"] for q in saved["queries"]] == [0, 2, 0]


def _matrix(tmp_path):
    path = tmp_path / "matrix.json"
    path.write_text(json.dumps({"shards": [{"shard": "probe-a", "kind": "probe"}]}))
    return path


def test_plan_without_github_output_prints_the_plan_instead_of_keyerror(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("GITHUB_OUTPUT", raising=False)
    assert swarm.plan_shards("", _matrix(tmp_path)) == 0
    out = capsys.readouterr().out
    assert 'matrix={"include": [{"shard": "probe-a", "kind": "probe"}]}' in out and "count=1" in out


def test_plan_writes_three_lines_and_reports_an_unwritable_output(tmp_path, monkeypatch, capsys):
    target = tmp_path / "gh-output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(target))
    assert swarm.plan_shards("", _matrix(tmp_path)) == 0
    assert target.read_text().splitlines() == [
        'matrix={"include": [{"shard": "probe-a", "kind": "probe"}]}', "count=1", "names=probe-a"]
    monkeypatch.setenv("GITHUB_OUTPUT", str(tmp_path))  # a directory
    assert swarm.plan_shards("", _matrix(tmp_path)) == 1
    assert "GITHUB_OUTPUT" in capsys.readouterr().out
