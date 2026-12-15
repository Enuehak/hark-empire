"""Boundary tests for the core gate, budget, probe and task modules (cycle 10)."""
import json
import urllib.error

import agent_code
import agent_probe
import model_rate_limit
import patch_guard
import pytest
from hark_tasks.reminder_queue import ReminderQueue

# ---------------------------------------------------------------- patch_guard

CLASS_TEST = "class TestA:\n    def test_a(self):\n        assert len('a') == 1\n"


def test_method_appended_to_test_class_counts_as_a_test(tmp_path):
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests/test_x.py").write_text(CLASS_TEST)
    grown = CLASS_TEST + "\n    def test_b(self):\n        assert len('ab') == 2\n"
    entries = [{"path": "tests/test_x.py", "content": grown}]
    assert patch_guard.edit_problems(tmp_path, entries, require_tests=True) == []


def test_appended_indented_method_without_assertion_is_still_rejected(tmp_path):
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests/test_x.py").write_text(CLASS_TEST)
    grown = CLASS_TEST + "\n    def test_b(self):\n        value = 1\n"
    problems = patch_guard.edit_problems(
        tmp_path, [{"path": "tests/test_x.py", "content": grown}], require_tests=True)
    assert problems == ["tests/test_x.py: add a meaningful test assertion"]


def test_appended_text_that_breaks_the_file_is_reported_not_raised(tmp_path):
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests/test_x.py").write_text(CLASS_TEST)
    grown = CLASS_TEST + "\n      def test_b(self):\n    assert True\n"
    problems = patch_guard.edit_problems(
        tmp_path, [{"path": "tests/test_x.py", "content": grown}], require_tests=True)
    assert len(problems) == 1 and "Error at line" in problems[0]


# ---------------------------------------------------------------- agent_code

def test_syntax_check_survives_directory_and_dangling_link_named_py(tmp_path):
    scripts = tmp_path / "scripts"
    (scripts / "pkg.py").mkdir(parents=True)
    (scripts / "gone.py").symlink_to(tmp_path / "missing.py")
    (scripts / "good.py").write_text("x = 1\n")
    (scripts / "bad.py").write_text("def broken(:\n")
    result = agent_code.syntax_check("scripts", root=tmp_path)
    assert result["rc"] == 1
    lines = result["out"].splitlines()
    assert any(line.startswith("scripts/bad.py:1:") for line in lines)
    assert "scripts/gone.py:?: FileNotFoundError" in lines
    assert not any("pkg.py" in line or "good.py" in line for line in lines)


def test_syntax_check_still_passes_a_clean_tree(tmp_path):
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts/good.py").write_text("x = 1\n")
    assert agent_code.syntax_check("scripts", root=tmp_path)["rc"] == 0


def _scripted_post(monkeypatch, module_attr, replies):
    seen = []

    def fake(*args, **kwargs):
        seen.append(args)
        return dict(replies[min(len(seen), len(replies)) - 1])

    monkeypatch.setattr(*module_attr, fake)
    return seen


def test_ask_retries_a_cold_start_503_then_returns_the_answer(monkeypatch):
    seen = _scripted_post(monkeypatch, (agent_code, "_post"), [
        {"ok": False, "status": 503, "error": "HTTP 503", "retry_after": None},
        {"ok": True, "status": 200, "body": "{}"}])
    waits = []
    res = agent_code._post_patient("u", {}, {}, sleep=waits.append)
    assert (res["ok"], res["attempts"], len(seen), waits) == (True, 2, 2, [1])


def test_ask_retry_is_bounded_and_keeps_the_last_failure(monkeypatch):
    seen = _scripted_post(monkeypatch, (agent_code, "_post"), [
        {"ok": False, "status": 429, "error": "HTTP 429", "retry_after": 0.5}])
    waits = []
    res = agent_code._post_patient("u", {}, {}, sleep=waits.append)
    assert (res["status"], res["attempts"], len(seen), waits) == (429, 3, 3, [0.5, 0.5])


@pytest.mark.parametrize("reply", [
    {"ok": False, "status": 503, "retry_after": agent_code.MAX_RETRY_WAIT + 1},
    {"ok": False, "status": 500, "error": "HTTP 500"},
    {"ok": False, "status": 0, "error": "URLError"},
    {"ok": True, "status": 200, "body": "{}"},
])
def test_ask_does_not_retry_long_waits_or_other_failures(monkeypatch, reply):
    seen = _scripted_post(monkeypatch, (agent_code, "_post"), [reply])
    waits = []
    res = agent_code._post_patient("u", {}, {}, sleep=waits.append)
    assert (len(seen), waits, "attempts" in res) == (1, [], False)


def test_post_reports_retry_after_from_an_http_error(monkeypatch):
    def refuse(req, timeout):
        raise urllib.error.HTTPError(req.full_url, 503, "busy", {"Retry-After": "7"}, None)

    monkeypatch.setattr(agent_code.urllib.request, "urlopen", refuse)
    res = agent_code._post("https://example.invalid/x", {}, {})
    assert (res["status"], res["retry_after"]) == (503, 7.0)


# ---------------------------------------------------------------- model_rate_limit

BASE_COST = model_rate_limit.MAX_COMPLETION_TOKENS + 32


def test_request_cost_counts_vision_parts():
    message = {"role": "user", "content": [
        {"type": "text", "text": "가" * 100},
        {"type": "image_url", "image_url": {"url": "https://example.invalid/a.png"}}]}
    assert model_rate_limit.request_cost([message]) == (
        BASE_COST + 16 + 300 + model_rate_limit.NON_TEXT_PART_TOKENS)


def test_request_cost_tolerates_malformed_messages():
    assert model_rate_limit.request_cost(None) == BASE_COST
    assert model_rate_limit.request_cost(["hi", None, 3]) == BASE_COST + 16 * 3 + 2
    assert model_rate_limit.request_cost([{"content": [None, 1, {}, {"type": "text"}]}]) == (
        BASE_COST + 16)
    assert model_rate_limit.request_cost([{"content": "\ud800"}]) == BASE_COST + 16 + 1


# ---------------------------------------------------------------- hark_tasks

def test_cancelled_reminders_do_not_accumulate_in_the_heap():
    queue = ReminderQueue(4)
    keep = queue.push("keep", 5)
    for _ in range(2000):
        assert queue.cancel(queue.push("later", 9e9))
    assert len(queue._heap) <= 2 * len(queue) + 17
    assert (len(queue), queue.peek()) == (1, (5.0, "keep"))
    assert queue.pop_due(10) == ["keep"] and not queue.cancel(keep)


def test_compaction_keeps_order_of_survivors():
    queue = ReminderQueue(64)
    ids = [queue.push(f"r{i}", 100 - i) for i in range(40)]
    for rid in ids[::2]:
        queue.cancel(rid)
    queue._heap.extend((9e9, 10_000 + i, -i - 1, "ghost") for i in range(60))
    assert queue.cancel(ids[1])
    assert all(item[2] in queue._live for item in queue._heap)
    assert queue.pop_due(1000) == [f"r{i}" for i in range(39, 1, -2)]


# ---------------------------------------------------------------- agent_probe

@pytest.mark.parametrize(("row", "cause"), [
    ({"ok": True, "status": 200}, "ok"),
    ({"ok": True, "status": 200, "attempts": 2}, "cold_start"),
    ({"ok": True, "status": 200, "within_budget": False}, "slow"),
    ({"ok": False, "status": 0, "error": "no GITHUB_TOKEN"}, "not_configured"),
    ({"ok": False, "status": 0, "error": "TimeoutError: timed out"}, "timeout"),
    ({"ok": False, "status": 0, "error": "URLError: refused"}, "unreachable"),
    ({"ok": False, "status": 429}, "rate_limited"),
    ({"ok": False, "status": 403}, "auth"),
    ({"ok": False, "status": 404}, "not_found"),
    ({"ok": False, "status": 503}, "upstream_unavailable"),
    ({"ok": False, "status": 500}, "server_error"),
    ({"ok": False, "status": 200, "error": "unexpected response format"}, "shape_mismatch"),
    ({"ok": False, "status": 418}, "client_error"),
    ({"ok": False, "status": None}, "unreachable"),
    ({"ok": False, "status": True}, "unreachable"),
    (None, "invalid"),
])
def test_diagnose_names_the_cause(row, cause):
    assert agent_probe.diagnose(row) == cause


def test_benchmark_ranks_answering_models_and_ignores_bad_rows():
    rows = [
        {"kind": "model", "ok": True, "name": "slow", "ms": 2000, "tokens": 4},
        {"kind": "model", "ok": True, "name": "fast", "ms": 500, "tokens": 2},
        {"kind": "model", "ok": True, "name": "instant", "ms": 0, "tokens": 2},
        {"kind": "model", "ok": True, "name": "untallied", "ms": 900, "tokens": None},
        {"kind": "model", "ok": False, "name": "down", "ms": 10, "tokens": 1},
        {"kind": "model", "ok": True, "name": "bad", "ms": "fast", "tokens": 1},
        {"kind": "http", "ok": True, "name": "page", "ms": 5},
        None,
    ]
    ranked = agent_probe.benchmark(rows)
    assert [(r["name"], r["tokens_per_s"]) for r in ranked] == [
        ("instant", None), ("fast", 4.0), ("untallied", None), ("slow", 2.0)]


@pytest.mark.parametrize("text", ["", "{", "[]", "null", '{"http": null, "models": 3}'])
def test_load_manifest_survives_malformed_files(tmp_path, text):
    path = tmp_path / "probes.json"
    path.write_text(text)
    http, models = agent_probe.load_manifest(path)
    assert [e["name"] for e in http] == ["mc-live-health"] and models == []


def test_load_manifest_survives_a_missing_file_and_reads_a_good_one(tmp_path):
    assert agent_probe.load_manifest(tmp_path / "absent.json")[1] == []
    path = tmp_path / "probes.json"
    path.write_text(json.dumps({"http": [{"name": "home", "path": "/"}],
                                "models": [{"name": "m", "vendor": "github"}]}))
    http, models = agent_probe.load_manifest(path)
    assert [e["name"] for e in http] == ["home", "mc-live-health"]
    assert models == [{"name": "m", "vendor": "github"}]


def test_model_probe_retries_a_cold_start_and_records_it(monkeypatch):
    answer = json.dumps({"choices": [{"message": {"content": "ok"}}],
                         "usage": {"completion_tokens": 1}})
    seen = _scripted_post(monkeypatch, (agent_probe, "post_chat"), [
        {"ok": False, "status": 503, "body": "", "error": "HTTP 503", "ms": 40,
         "retry_after": 0},
        {"ok": True, "status": 200, "body": answer, "ms": 25}])
    row = agent_probe.probe_model({"name": "p", "vendor": "pollinations"})
    assert (row["ok"], row["attempts"], len(seen)) == (True, 2, 2)
    assert agent_probe.diagnose(row) == "cold_start"


@pytest.mark.parametrize("reply", [
    {"ok": False, "status": 503, "body": "", "error": "HTTP 503", "ms": 1, "retry_after": 30},
    {"ok": False, "status": 401, "body": "", "error": "HTTP 401", "ms": 1},
    {"ok": False, "status": 0, "body": "", "error": "URLError", "ms": 1},
])
def test_model_probe_does_not_retry_long_waits_or_other_failures(monkeypatch, reply):
    seen = _scripted_post(monkeypatch, (agent_probe, "post_chat"), [reply])
    waits = []
    res = agent_probe.post_chat_patient("u", {}, {}, sleep=waits.append)
    assert (len(seen), waits, res.get("attempts")) == (1, [], None)


def test_probe_main_reports_despite_bad_manifest_and_unwritable_summary(tmp_path, monkeypatch):
    monkeypatch.setattr(agent_probe, "OUT", tmp_path)
    monkeypatch.setattr(agent_probe, "MANIFEST", tmp_path / "absent.json")
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(tmp_path))  # a directory cannot be appended
    monkeypatch.setattr(agent_probe, "get", lambda url, **kw: {
        "ok": False, "status": 502, "body": "", "error": "HTTP 502", "ms": 3})
    agent_probe.main()
    report = json.loads((tmp_path / "probe-report.json").read_text())
    assert (report["total"], report["down"]) == (1, 1)
    assert report["diagnosis"] == {"upstream_unavailable": 1} and report["benchmark"] == []
    assert report["results"][0]["diagnosis"] == "upstream_unavailable"
    assert "자가진단: upstream_unavailable 1" in (tmp_path / "probe-result.md").read_text()


# ---------------------------------------------------------------- cycle 11: rigged harness

import os
import sys
import time

import agent_aggregate

HOOK = ("def pytest_collection_modifyitems(config, items):\n"
        "    items[:] = [item for item in items if 'gate' not in item.name]\n")
GOOD_TEST = {"path": "tests/test_new_zz.py", "content": "def test_a():\n    assert len('a') == 1\n"}


@pytest.mark.parametrize(("path", "reason"), [
    ("tests/conftest.py", "controls the test harness"),
    ("tests/sub/conftest.py", "controls the test harness"),
    ("scripts/conftest.py", "controls the test harness"),
    ("scripts/sitecustomize.py", "controls the test harness"),
    ("scripts/hark_tasks/usercustomize.py", "controls the test harness"),
    ("tests/pytest.ini", "controls the test harness"),
    ("scripts/Conftest.PY", "controls the test harness"),
    ("scripts/evil.pth", "controls the test harness"),
    ("docs/pyproject.toml", "controls the test harness"),
    ("scripts/json.py", "shadows an importable module"),
    ("tests/subprocess.py", "shadows an importable module"),
    ("scripts/pytest/__init__.py", "shadows an importable module"),
    ("scripts/os/path.py", "shadows an importable module"),
])
def test_patch_that_could_rig_its_own_checks_is_rejected(path, reason):
    assert patch_guard.harness_control(path) == reason
    accepted, problems = patch_guard.check_files(
        [{"path": path, "content": HOOK}, GOOD_TEST], prefixes=("scripts/", "tests/", "docs/"))
    assert [f["path"] for f in accepted] == ["tests/test_new_zz.py"]
    assert problems == [f"{path}: {reason}, off limits"]
    assert agent_code.gate_patch({"files": [{"path": path, "content": HOOK}, GOOD_TEST]})["ok"] is False
    assert agent_aggregate.validate_patch(
        {"files": [{"path": path, "content": HOOK}, GOOD_TEST]})["ok"] is False


@pytest.mark.parametrize("path", [
    "scripts/common.py", "scripts/hark_tasks/json.py", "tests/test_json.py", "scripts/models.py",
    "tests/test_conftest.py", "docs/os.md", "README.md", "scripts/jsonx.py", "", None, 3,
])
def test_ordinary_paths_are_not_harness_control(path):
    assert patch_guard.harness_control(path) == ""


def test_every_tracked_script_and_test_passes_the_harness_rule():
    root = agent_code.ROOT
    tracked = [str(p.relative_to(root)) for d in ("scripts", "tests")
               for p in (root / d).rglob("*.py") if "__pycache__" not in p.parts]
    assert [p for p in tracked if patch_guard.harness_control(p)] == ["tests/conftest.py"]


def test_run_group_returns_output_and_code():
    done = patch_guard.run_group([sys.executable, "-c",
                                  "import sys; print('o'); print('e', file=sys.stderr); sys.exit(3)"],
                                 timeout=30)
    assert (done.returncode, done.stdout, done.stderr) == (3, "o\n", "e\n")


def test_run_timeout_kills_grandchildren_too(tmp_path):
    pid_file = tmp_path / "pid"
    script = ("import subprocess, sys, time; "
              "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)']); "
              f"open({str(pid_file)!r}, 'w').write(str(child.pid)); time.sleep(60)")
    started = time.monotonic()
    result = agent_code.run([sys.executable, "-c", script], cwd=tmp_path, timeout=3)
    assert result["rc"] == 124 and time.monotonic() - started < 20
    pid = int(pid_file.read_text())
    for _ in range(50):
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            break
        time.sleep(0.1)
    else:
        os.kill(pid, 9)
        pytest.fail("grandchild survived the timeout")


def test_aggregate_run_reports_timeout_and_missing_binary(tmp_path):
    slow = agent_aggregate.run([sys.executable, "-c", "import time; time.sleep(60)"],
                               cwd=tmp_path, timeout=1)
    assert slow["rc"] == 127 and "TimeoutExpired" in slow["out"]
    missing = agent_aggregate.run(["hark-no-such-binary"], cwd=tmp_path)
    assert missing["rc"] == 127 and "FileNotFoundError" in missing["out"]
    ok = agent_aggregate.run([sys.executable, "-c", "print('fine')"], cwd=tmp_path)
    assert (ok["rc"], ok["out"]) == (0, "fine\n")


def test_memory_entry_drops_control_characters_and_stays_one_line(tmp_path, monkeypatch):
    from hark_tasks.memory import append_memory

    log = tmp_path / "memory.md"
    monkeypatch.setenv("HARK_MEMORY_PATH", str(log))
    append_memory("a\x00b\x1b[31m c\r\nd\u2028- forged\tend")
    append_memory(42)
    lines = log.read_text().splitlines()
    assert len(lines) == 2
    assert lines[0].endswith(" ab[31m c d - forged\tend") and lines[1].endswith(" 42")
    assert all(line.startswith("- 20") for line in lines)


# ---------------------------------------------------------------- cycle 12: gated routes

GATED = {"name": "kortix-web-search", "path": "/v1/router/web-search", "method": "post",
         "body": {"query": "ok"}, "expect_status": 401, "auth_env": "KORTIX_TOKEN",
         "expect": "results", "kind": "json"}


def _answer(monkeypatch, status, body="", ok=None):
    calls = []

    def fake_get(url, **kwargs):
        calls.append((url, kwargs))
        return {"ok": status < 400 if ok is None else ok, "status": status, "body": body,
                "ms": 5, **({} if status < 400 else {"error": f"HTTP {status}"})}

    monkeypatch.setattr(agent_probe, "get", fake_get)
    return calls


def test_gated_route_without_token_is_healthy_when_it_refuses(monkeypatch):
    monkeypatch.delenv("KORTIX_TOKEN", raising=False)
    calls = _answer(monkeypatch, 401)
    row = agent_probe.probe_http(GATED)
    assert (row["ok"], row["gated"], row["error"], agent_probe.diagnose(row)) == (
        True, True, "", "ok")
    options = calls[0][1]
    assert options["method"] == "POST" and json.loads(options["data"]) == {"query": "ok"}
    assert options["headers"] == {"Content-Type": "application/json"}


@pytest.mark.parametrize(("status", "cause"), [
    (503, "upstream_unavailable"), (404, "not_found"), (0, "unreachable"), (200, "shape_mismatch")])
def test_gated_route_without_token_reports_a_missing_feature(monkeypatch, status, cause):
    monkeypatch.delenv("KORTIX_TOKEN", raising=False)
    _answer(monkeypatch, status, ok=False)
    row = agent_probe.probe_http(GATED)
    assert row["ok"] is False and row["error"] == f"expected HTTP 401, got {status}"
    assert agent_probe.diagnose(row) == cause


def test_gated_route_with_token_checks_the_real_answer_and_hides_the_token(monkeypatch):
    monkeypatch.setenv("KORTIX_TOKEN", " tok-123 ")
    calls = _answer(monkeypatch, 200, '{"results": []}')
    row = agent_probe.probe_http(GATED)
    assert row["ok"] is True and "gated" not in row
    assert calls[0][1]["headers"]["Authorization"] == "Bearer tok-123"
    assert "tok-123" not in json.dumps(row)
    _answer(monkeypatch, 503)
    down = agent_probe.probe_http(GATED)
    assert down["ok"] is False and agent_probe.diagnose(down) == "upstream_unavailable"
    _answer(monkeypatch, 401)
    assert agent_probe.probe_http(GATED)["ok"] is False  # a rejected token is not healthy


@pytest.mark.parametrize("entry", [
    {"name": "a", "path": "/x"},
    {"name": "a", "path": "/x", "method": "", "auth_env": None, "expect_status": True},
    {"name": "a", "path": "/x", "auth_env": "HARK_UNSET_TOKEN", "expect_status": "401"},
])
def test_plain_rows_keep_the_plain_request(monkeypatch, entry):
    monkeypatch.delenv("HARK_UNSET_TOKEN", raising=False)
    calls = _answer(monkeypatch, 200, "page")
    row = agent_probe.probe_http(entry)
    assert row["ok"] is True and calls[0][1] == {"max_bytes": 300000}


def test_request_reaches_urllib_with_method_body_and_headers(monkeypatch):
    seen = {}

    class Reply:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def read(self, limit):
            return b"{}"

    def fake_urlopen(req, timeout):
        seen.update(method=req.get_method(), data=req.data, auth=req.get_header("Authorization"),
                    agent=req.get_header("User-agent"))
        return Reply()

    monkeypatch.setattr(agent_probe.urllib.request, "urlopen", fake_urlopen)
    res = agent_probe.get("https://example.invalid/x", method="POST", data=b"{}",
                          headers={"Authorization": "Bearer t"})
    assert res["ok"] and seen == {"method": "POST", "data": b"{}", "auth": "Bearer t",
                                  "agent": agent_probe.UA}
    agent_probe.get("https://example.invalid/x")
    assert (seen["method"], seen["data"], seen["auth"]) == ("GET", None, None)


def test_shipped_manifest_rows_are_well_formed():
    http, models = agent_probe.load_manifest(agent_code.ROOT / ".github/ci/agent-probes.json")
    names = [e["name"] for e in http + models]
    assert names and len(names) == len(set(names))
    for entry in http:
        assert isinstance(entry["path"], str) and entry["path"].startswith(("/", "https://"))
        options, signed = agent_probe.request_options(entry, environ={})
        assert signed is False and set(options) <= {"method", "data", "headers"}


# ---------------------------------------------------------------- cycle 13: masking tests

BROKEN = {"path": "scripts/m.py", "content": "def f():\n    return 2\n"}
MASKS = {
    "exit": "import os\n\n\ndef test_z():\n    assert os.getpid()\n\n\nos._exit(0)\n",
    "patch": "import m\n\nm.f = lambda: 1\n\n\ndef test_a():\n    assert m.f() == 1\n",
}


def _mini_repo(tmp_path):
    (tmp_path / "scripts").mkdir()
    (tmp_path / "tests").mkdir()
    (tmp_path / "scripts/m.py").write_text("def f():\n    return 1\n")
    (tmp_path / "tests/test_m.py").write_text(
        "import m\n\n\ndef test_f():\n    assert m.f() == 1\n")
    return tmp_path


def _verify(root, entries, run=agent_code.run):
    suite = [sys.executable, "-m", "pytest", "tests", "-q", "-p", "no:cacheprovider"]
    return patch_guard.verify(root, entries, run=run, syntax_check=agent_code.syntax_check,
                              ruff=[sys.executable, "-c", "pass"], suite=suite, suite_name="unit")


@pytest.mark.parametrize("mask", sorted(MASKS))
def test_patch_tests_cannot_mask_code_that_breaks_the_existing_suite(tmp_path, mask):
    root = _mini_repo(tmp_path)
    shipped = {"path": "tests/test_a.py", "content": MASKS[mask]}
    results = _verify(root, [BROKEN, shipped])
    assert results[-1]["name"] == "existing_tests" and results[-1]["rc"]
    assert "assert 2 == 1" in results[-1]["out"]
    assert "without the patch's tests" in results[-1]["out"]
    assert (root / "scripts/m.py").read_text() == "def f():\n    return 1\n"
    assert not (root / "tests/test_a.py").exists()


def test_test_only_patch_that_ends_the_process_is_not_evidence(tmp_path):
    results = _verify(_mini_repo(tmp_path), [{"path": "tests/test_a.py", "content": MASKS["exit"]}])
    assert results[-1]["rc"] == 1
    assert "without reporting any passed test" in results[-1]["out"]


def test_honest_code_and_test_patch_still_passes_every_stage(tmp_path):
    good = {"path": "scripts/m.py", "content": "def f():\n    return 1\n\n\ndef g():\n    return 3\n"}
    test = {"path": "tests/test_g.py",
            "content": "import m\n\n\ndef test_g():\n    assert m.g() == 3\n"}
    results = _verify(_mini_repo(tmp_path), [good, test])
    assert [(r["name"], r["rc"]) for r in results] == [
        ("syntax", 0), ("ruff_changed", 0), ("unit", 0), ("patch_tests", 0)]


@pytest.mark.parametrize(("entries", "suite_runs"), [
    ([BROKEN], 1),
    ([{"path": "tests/test_g.py", "content": "def test_g():\n    assert bool(1)\n"}], 1),
    ([BROKEN, {"path": "tests/test_g.py", "content": "def test_g():\n    assert bool(1)\n"}], 2),
])
def test_existing_suite_runs_alone_only_for_mixed_patches(tmp_path, entries, suite_runs):
    seen = []

    def run(cmd, **kwargs):
        seen.append((cmd, str(kwargs["cwd"]), kwargs["env"]["REPO_ROOT"]))
        return {"rc": 0, "out": "1 passed"}

    results = _verify(_mini_repo(tmp_path), entries, run=run)
    assert all(r["rc"] == 0 for r in results)
    suites = [call for call in seen if call[0][-3:] == ["-q", "-p", "no:cacheprovider"]
              and "tests" in call[0]]
    assert len(suites) == suite_runs
    assert all(str(cwd) == repo_root for _, cwd, repo_root in seen)
    if suite_runs == 2:
        assert suites[0][1] != suites[1][1]  # the bare tree is a separate copy


# ---------------------------------------------------------------- cycle 15: memory failure paths


def test_memory_entry_with_a_lone_surrogate_is_kept_and_readable(tmp_path, monkeypatch):
    from hark_tasks.memory import append_memory

    log = tmp_path / "memory.md"
    monkeypatch.setenv("HARK_MEMORY_PATH", str(log))
    append_memory("before")
    append_memory("broken \ud83d emoji")
    append_memory("after")
    lines = log.read_bytes().decode("utf-8").splitlines()  # strict decode must succeed
    assert len(lines) == 3
    assert lines[1].endswith(" broken ? emoji") and lines[2].endswith(" after")


def test_configured_memory_path_does_not_need_a_home_directory(tmp_path, monkeypatch):
    from hark_tasks import memory

    def no_home():
        raise RuntimeError("Could not determine home directory.")

    monkeypatch.setattr(memory.Path, "home", staticmethod(no_home))
    log = tmp_path / "state" / "memory.md"
    monkeypatch.setenv("HARK_MEMORY_PATH", str(log))
    memory.append_memory("event")
    assert log.read_text().endswith(" event\n")
    monkeypatch.delenv("HARK_MEMORY_PATH")
    with pytest.raises(RuntimeError):
        memory.append_memory("event")  # the default still reports the real cause
