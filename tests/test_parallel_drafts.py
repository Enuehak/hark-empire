"""Parallel drafting in the auto-coding agent.

Drafts come from independent models, so select_patch asks for them at the same time and an
attempt waits for the slowest needed draft instead of the sum. A model that refuses for good
(401/403/404/410, no token, unknown vendor) is skipped for the rest of the run instead of
costing a draft slot on every attempt.
"""
import json
import threading
import time

import agent_code as code
import pytest


def candidate(value):
    return {"summary": "update", "files": [{"path": "docs/demo.md", "content": value}]}


def reply(obj, status=200):
    body = {"choices": [{"message": {"content": json.dumps(obj)}}]}
    return {"ok": True, "status": status, "ms": 1, "body": json.dumps(body)}


def refusal(status):
    return {"ok": False, "status": status, "ms": 1, "body": "", "error": f"HTTP {status} no access"}


@pytest.fixture
def tree(tmp_path, monkeypatch):
    monkeypatch.setattr(code, "ROOT", tmp_path)
    monkeypatch.setattr(code, "DRAFT_WORKERS", 2)
    return tmp_path


A, B, C, D = ("v", "a", "Fa"), ("v", "b", "Fb"), ("v", "c", "Fc"), ("v", "d", "Fd")


def test_two_drafts_are_requested_at_the_same_time(tree, monkeypatch):
    gate = threading.Barrier(2, timeout=5)  # only passes if both calls are in flight together

    def ask(vendor, model, messages):
        gate.wait()
        return reply(candidate("same"))

    monkeypatch.setattr(code, "ask", ask)
    calls = []
    winner, errors = code.select_patch([A, B], [], "prompt", calls, 0)
    assert not errors and winner["model"] == "a"
    assert [c["model"] for c in calls] == ["a", "b"]  # records keep the rotation order


def test_wall_time_is_the_slowest_draft_not_the_sum(tree, monkeypatch):
    def ask(vendor, model, messages):
        time.sleep(0.3)
        return reply(candidate("same"))

    monkeypatch.setattr(code, "ask", ask)
    t0 = time.monotonic()
    winner, errors = code.select_patch([A, B], [], "prompt", [], 0)
    parallel = time.monotonic() - t0
    monkeypatch.setattr(code, "DRAFT_WORKERS", 1)
    t0 = time.monotonic()
    code.select_patch([A, B], [], "prompt", [], 0)
    sequential = time.monotonic() - t0
    assert winner and not errors
    assert parallel < 0.5 <= sequential


def test_call_count_does_not_grow(tree, monkeypatch):
    """Only as many authors as missing drafts are asked, so rate limits are not spent faster."""
    asked = []
    monkeypatch.setattr(code, "ask", lambda v, m, msgs: asked.append(m) or reply(candidate("x")))
    code.select_patch([A, B, C, D], [], "prompt", [], 0)
    assert sorted(asked) == ["a", "b"]


def test_a_failed_draft_is_replaced_in_the_next_wave_with_its_rejection(tree, monkeypatch):
    prompts = {}

    def ask(vendor, model, messages):
        prompts[model] = messages[-1]["content"]
        return reply({"summary": ""} if model == "a" else candidate("same"))

    monkeypatch.setattr(code, "ask", ask)
    calls = []
    winner, _ = code.select_patch([A, B, C], [], "prompt", calls, 0)
    assert winner and winner["model"] == "b"
    assert [c["model"] for c in calls] == ["a", "b", "c"]
    assert "Rejected" not in prompts["b"] and "Rejected" in prompts["c"]
    assert calls[0]["rejected"] and calls[2]["phase"] == "repair"


@pytest.mark.parametrize("status", [401, 403, 404, 410])
def test_refusing_model_is_dropped_for_the_rest_of_the_run(tree, monkeypatch, status):
    asked = []

    def ask(vendor, model, messages):
        asked.append(model)
        return refusal(status) if model == "a" else reply(candidate("same"))

    monkeypatch.setattr(code, "ask", ask)
    dead, calls = set(), []
    for attempt in range(3):
        code.select_patch([A, B, C], [], "prompt", calls, attempt, dead=dead)
    assert dead == {("v", "a")}
    assert asked.count("a") == 1
    assert code.unusable(calls[0]) and not any(code.unusable(c) for c in calls[1:])


@pytest.mark.parametrize("res", [
    {"ok": False, "status": 429, "error": "HTTP 429"},
    {"ok": False, "status": 503, "error": "HTTP 503"},
    {"ok": False, "status": 0, "error": "TimeoutError"},
    {"ok": False, "status": None, "error": "URLError"},
])
def test_busy_or_slow_models_stay_in_the_panel(tree, monkeypatch, res):
    monkeypatch.setattr(code, "ask", lambda v, m, msgs: res if m == "a" else reply(candidate("s")))
    dead = set()
    code.select_patch([A, B, C], [], "prompt", [], 0, dead=dead)
    assert dead == set()


def test_no_token_and_unknown_vendor_count_as_refusals():
    assert code.unusable({"ok": False, "error": "no GITHUB_TOKEN"})
    assert code.unusable({"ok": False, "error": "unknown vendor x"})
    assert not code.unusable({"ok": True, "status": 404})


def test_every_model_refused_is_reported_plainly(tree, monkeypatch):
    winner, errors = code.select_patch([A, B], [], "prompt", [], 1, dead={("v", "a"), ("v", "b")})
    assert winner is None and errors == ["every model refused this run"]


def test_dead_judge_is_not_asked(tree, monkeypatch):
    judge_dead, judge_ok = ("v", "j1", "Fj"), ("v", "j2", "Fk")
    asked = []

    def ask(vendor, model, messages):
        asked.append(model)
        if model in ("a", "b"):
            return reply(candidate(model))
        return reply({"choice": "B"})

    monkeypatch.setattr(code, "ask", ask)
    winner, _ = code.select_patch([A, B], [judge_dead, judge_ok], "prompt", [], 0,
                                       dead={("v", "j1")})
    assert winner["model"] == "b" and "j1" not in asked and "j2" in asked


def test_an_exception_in_one_author_does_not_sink_the_wave(tree, monkeypatch):
    def panel_call(member, phase, prompt, calls):
        if member[1] == "a":
            raise RuntimeError("boom")
        calls.append({"vendor": "v", "model": member[1], "ok": True})
        return candidate("same")

    monkeypatch.setattr(code, "panel_call", panel_call)
    calls = []
    winner, _ = code.select_patch([A, B, C], [], "prompt", calls, 0)
    assert winner and calls[0]["error"] == "RuntimeError" and "rejected" in calls[0]


@pytest.mark.parametrize("raw, expected", [(None, 2), ("", 2), ("1", 1), ("0", 1), ("4", 4),
                                           ("x", 2)])
def test_worker_setting(raw, expected):
    assert code._draft_workers(raw) == expected


def test_weak_tests_are_still_never_accepted_in_parallel(tmp_path, monkeypatch):
    """The safety gate is the same in parallel: a patch whose test asserts nothing never ships."""
    monkeypatch.setattr(code, "DRAFT_WORKERS", 2)
    monkeypatch.setattr(code, "ROOT", tmp_path)
    monkeypatch.setattr(code, "OUT", tmp_path)
    monkeypatch.setattr(code, "UI_REPORT", "")
    monkeypatch.setattr(code, "TASK", "update demo")
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    monkeypatch.delenv("AI_TRY_GITHUB", raising=False)
    monkeypatch.setattr(code, "context", lambda: "snapshot")
    monkeypatch.setattr(code, "github_catalog", lambda token: [])
    monkeypatch.setattr(code, "static_analysis", lambda: {"findings": [], "todos": [], "checks": []})
    monkeypatch.setattr(code, "apply_and_verify", lambda files: pytest.fail("weak tests passed the gate"))
    weak = {"summary": "update", "files": [
        {"path": "scripts/tool.py", "content": "x = 1"},
        {"path": "tests/test_tool.py", "content": "def test_x():\n    assert True\n"}]}
    monkeypatch.setattr(code, "ask", lambda v, m, msgs: reply(weak))
    code.main()
    report = json.loads((tmp_path / "code-report.json").read_text())
    assert not report["patch_ready"]
    assert all(c.get("rejected") for c in report["panel_calls"])
    assert report["unusable_models"] == []
