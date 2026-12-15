"""블라인드 감사에 들어가는 실측 요약(facts_from)이 UI 리포트를 제대로 읽는지.

agent_ui 는 검사 항목을 {"code": ...} 로 쓰는데 agent_audit 이 오래 "name" 으로 읽어
콘솔 오류 수가 늘 0 으로 감사 패널에 전달됐다. 그 회귀를 고정한다.
"""
import json

import agent_audit


def test_auditor_recovers_from_timeout_and_counts_one_complete_vote_per_family(monkeypatch, tmp_path):
    families = ["offline", "v1", "v2", "Meta", "meta", "other"]
    monkeypatch.setattr(agent_audit, "panel", lambda: [("test", m, m) for m in families])
    monkeypatch.setattr(agent_audit, "OUT", tmp_path)
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)

    def ask(vendor, model, messages):
        if model == "offline":
            raise TimeoutError()
        score = {"Meta": 71, "other": 81}.get(model, 0)
        text = '{"score":40,"score":60}' if model == "v1" else json.dumps({"score": score})
        choice = {"message": {"content": text}, "finish_reason": "length" if model == "v2" else "stop"}
        return {"ok": True, "body": json.dumps({"choices": [choice]})}

    monkeypatch.setattr(agent_audit, "ask", ask)
    report = agent_audit.run_audit({}, {})
    assert report["panel_ok"] == 2 and report["median"] == 76
    assert report["panel"][0]["error"] == "TimeoutError"


def test_panel_counts_each_family_once_and_discards_malformed_votes(monkeypatch, tmp_path):
    answers = iter([
        {"score": True}, {"score": 999}, {"score": 90, "deductions": ["bad"]},
        {"score": 70, "deductions": [{"item": "latency"}] * 3},
        {"score": 80, "deductions": [{"item": "latency"}]},
    ])

    def ask(*args):
        message = {"content": json.dumps(next(answers))}
        return {"ok": True, "body": json.dumps({"choices": [{"message": message}]})}

    monkeypatch.setattr(agent_audit, "panel", lambda: [("local", "demo", str(i)) for i in range(5)])
    monkeypatch.setattr(agent_audit, "ask", ask)
    monkeypatch.setattr(agent_audit, "OUT", tmp_path)
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    report = agent_audit.run_audit({}, {})
    assert report["panel_ok"] == 2
    assert report["median"] == 75
    assert report["deductions"][0]["votes"] == 2


def surface(name, **extra):
    base = {"name": name, "kind": "http", "status": 200, "ms": 120, "budget_ms": 3000,
            "within_budget": True, "ok": True, "expect_found": True}
    base.update(extra)
    return base


def test_console_errors_are_counted_from_the_code_key():
    ui = {"desktop": {"score": 77, "passed": False, "issues": ["console errors"],
                      "checks": [{"code": "console_clean_home_1440", "ok": False},
                                 {"code": "hscroll_home_1440", "ok": False}]}}

    facts = agent_audit.facts_from(ui, {"results": []})

    assert facts["ui_audit"]["desktop"]["console_errors"] == 1


def test_console_errors_also_accept_the_legacy_name_key():
    ui = {"mobile": {"checks": [{"name": "console_clean_chat_390", "ok": False}]}}

    assert agent_audit.facts_from(ui, {})["ui_audit"]["mobile"]["console_errors"] == 1


def test_passing_console_checks_are_not_counted():
    ui = {"desktop": {"checks": [{"code": "console_clean_home_1440", "ok": True}]}}

    assert agent_audit.facts_from(ui, {})["ui_audit"]["desktop"]["console_errors"] == 0


def test_surfaces_come_from_http_probes_only_and_keep_measurements():
    probe = {"results": [surface("home", status=200, ms=90),
                         surface("pulse-api", expect_found=False, ok=False),
                         {"name": "github-model", "kind": "model", "ok": True},
                         "broken-entry"]}

    facts = agent_audit.facts_from({}, probe)

    names = [row["surface"] for row in facts["surfaces"]]
    assert len(names) == 2 and any("첫 화면" in name for name in names)
    pulse = facts["surfaces"][1]
    assert pulse["answered_ok"] is False and pulse["expected_marker_found"] is False


def test_probe_and_ui_payloads_that_are_not_objects_do_not_raise():
    assert agent_audit.facts_from([], "not-a-probe")["surfaces"] == []
    assert agent_audit.facts_from("not-ui", [])["ui_audit"] == {}


def test_regression_block_marks_slow_and_missing_tools():
    probe = {"results": [surface("autoheal-tool", ok=False),
                         surface("memory-hub", expect_found=False),
                         surface("slow-api", within_budget=False)],
             "latency_ms": {"median": 400, "max": 5200}}

    regression = agent_audit.facts_from({}, probe)["regression"]

    assert regression["tool_execution"]["ok"] is False
    assert regression["memory_recall"]["ok"] is False
    assert regression["latency"]["over_budget"] == ["slow-api"]
    assert regression["ok"] is False


def test_route_picks_a_task_runner_kind_for_every_deduction():
    assert agent_audit.route([{"item": "crash loop", "why": "restart"}]) == "stability_perf_audit"
    assert agent_audit.route([{"item": "slow api", "why": "latency"}]) == "fleet_deep_check"
    assert agent_audit.route([{"item": "contrast", "why": "글자"}, {}]) == "ui_polish"
