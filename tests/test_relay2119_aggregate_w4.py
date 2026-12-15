"""agent_aggregate 경계 테스트 (relay w4) — open_ops_pr/main, 네트워크·실제 git 없음.

이미 다뤄진 load/find/validate_patch/classify_failure/failure_cause*/
capped_lines/run/syntax_check/open_pr/server_post/ruff_cmd/ensure_label 은
제외하고, 남은 open_ops_pr 와 main 의 경계만 가짜 실행기로 검증한다.
"""
import json
import re
from pathlib import Path

import agent_aggregate as agg


def _install_fake(monkeypatch, tmp_path, *, open_prs=None, label_rc=0,
                  git_rc=None, git_out=None, pr_result=None):
    """agg.run/ensure_label/ROOT/OUT 을 tmp 기반 가짜로 교체하고 호출 기록 반환."""
    calls = []
    git_rc = git_rc or {}
    git_out = git_out or {}

    def fake_run(cmd, cwd=None, timeout=600, env=None):
        calls.append(list(cmd))
        if cmd[:3] == ["gh", "pr", "list"]:
            return open_prs or {"rc": 0, "out": "", "ms": 0}
        if cmd[:3] == ["gh", "pr", "create"]:
            return pr_result or {"rc": 0, "out": "", "ms": 0}
        verb = cmd[1] if cmd and cmd[0] == "git" and len(cmd) > 1 else ""
        return {"rc": git_rc.get(verb, 0), "out": git_out.get(verb, ""), "ms": 0}

    monkeypatch.setattr(agg, "run", fake_run)
    monkeypatch.setattr(agg, "ensure_label",
                        lambda: {"rc": label_rc, "out": "", "ms": 0})
    monkeypatch.setattr(agg, "ROOT", tmp_path)
    monkeypatch.setattr(agg, "OUT", tmp_path / "out")
    (tmp_path / "out").mkdir(exist_ok=True)
    return calls


def test_open_ops_pr_skips_when_auto_govern_pr_already_open(tmp_path, monkeypatch):
    calls = _install_fake(
        monkeypatch, tmp_path,
        open_prs={"rc": 0, "out": "agent/audit-20261215-2100\n", "ms": 0})
    monkeypatch.setattr(agg, "ensure_label",
                        lambda: (_ for _ in ()).throw(AssertionError("호출 금지")))
    res = agg.open_ops_pr({"median": 90, "actions": [{"kind": "x"}]})
    assert res == {"ok": False,
                   "skipped": "an auto-govern pull request is already open"}
    # 목록 조회 1회만 하고 파일·브랜치 작업으로 진행하지 않는다.
    assert len(calls) == 1
    assert not (tmp_path / "govern").exists()


def test_open_ops_pr_pr_list_failure_does_not_skip_and_push_failure_reports(
        tmp_path, monkeypatch):
    _install_fake(
        monkeypatch, tmp_path,
        open_prs={"rc": 1, "out": "gh unavailable", "ms": 0},
        git_rc={"push": 1},
        git_out={"commit": "c" * 400, "push": "p" * 400})
    res = agg.open_ops_pr({})
    assert res["ok"] is False
    assert res["error"] == "commit/push failed"
    assert re.fullmatch(r"agent/audit-\d{8}-\d{4}", res["branch"])
    # detail 은 commit+push 출력의 마지막 500자만 남긴다.
    assert len(res["detail"]) == 500
    assert res["detail"].endswith("p" * 400)
    # 빈 audit 여도 요청 JSON 은 기본값으로 만들어진다.
    requests = list((tmp_path / "govern" / "ops-requests").glob("*.json"))
    assert len(requests) == 1
    payload = json.loads(requests[0].read_text(encoding="utf-8"))
    assert payload == {"version": 1, "source": "blind-audit-panel",
                       "generated": None, "median": None, "panel": None,
                       "actions": []}
    # PR 본문은 push 실패 시 만들지 않는다.
    assert not (tmp_path / "out" / "ops-pr-body.md").exists()


def test_open_ops_pr_success_caps_body_deductions_at_eight(tmp_path, monkeypatch):
    deductions = [{"item": f"항목{i}", "why": "이유", "fix": "수정"}
                  for i in range(10)]
    calls = _install_fake(
        monkeypatch, tmp_path,
        pr_result={"rc": 0, "ms": 0,
                   "out": "creating...\nhttps://github.com/o/r/pull/7\n"})
    res = agg.open_ops_pr({"generated": "2026-12-15", "median": 88,
                           "panel_ok": 3, "actions": [{"kind": "polish"}],
                           "deductions": deductions, "verdicts": {"a": 1}})
    assert res["ok"] is True
    assert res["url"] == "https://github.com/o/r/pull/7"
    assert res["labelled"] is True
    assert re.fullmatch(r"govern/ops-requests/\d{8}-\d{4}\.json", res["request"])
    payload = json.loads((tmp_path / res["request"]).read_text(encoding="utf-8"))
    assert payload["median"] == 88 and payload["actions"] == [{"kind": "polish"}]
    body = (tmp_path / "out" / "ops-pr-body.md").read_text(encoding="utf-8")
    assert "항목7" in body and "항목8" not in body
    pr_cmd = [c for c in calls if c[:3] == ["gh", "pr", "create"]][0]  # noqa: RUF015
    assert pr_cmd[pr_cmd.index("--label") + 1] == agg.LABEL
    assert pr_cmd[pr_cmd.index("--head") + 1] == res["branch"]


def test_open_ops_pr_label_and_pr_failure_omits_label_flag(tmp_path, monkeypatch):
    calls = _install_fake(
        monkeypatch, tmp_path, label_rc=1,
        pr_result={"rc": 1, "out": "no pull request created", "ms": 0})
    res = agg.open_ops_pr({"median": 50, "panel_ok": 1,
                           "deductions": None, "actions": None})
    assert res["ok"] is False
    assert res["url"] == ""
    assert res["labelled"] is False
    pr_cmd = [c for c in calls if c[:3] == ["gh", "pr", "create"]][0]  # noqa: RUF015
    assert "--label" not in pr_cmd


def test_open_ops_pr_add_failure_alone_blocks_pr(tmp_path, monkeypatch):
    calls = _install_fake(monkeypatch, tmp_path, git_rc={"add": 1})
    res = agg.open_ops_pr({"median": 70, "actions": []})
    assert res["ok"] is False
    assert res["error"] == "commit/push failed"
    # add 가 실패해도 commit/push 는 시도하지만 PR 생성까지는 가지 않는다.
    verbs = [c[1] for c in calls if c and c[0] == "git"]
    assert verbs[-3:] == ["add", "commit", "push"]
    assert not any(c[:3] == ["gh", "pr", "create"] for c in calls)


def test_main_writes_reports_without_publish_or_token(tmp_path, monkeypatch):
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    monkeypatch.setattr(agg, "OUT", tmp_path)
    monkeypatch.setattr(agg, "PUBLISH", False)
    monkeypatch.setattr(agg, "AUDIT", False)
    monkeypatch.setattr(agg, "TOKEN", "")
    monkeypatch.setattr(agg, "TASK", "경계 점검")
    monkeypatch.setattr(agg, "find_in",
                        lambda artifact, name: Path(artifact) / name)
    surface = [{"name": n, "ok": True, "status": 200, "ms": 5, "url": "u"}
               for n in agg.GOVERNED_SURFACES]
    data = {
        "ui-desktop/ui-report.json": {"score": 100, "passed": True,
                                      "issues": ["겹침", "겹침"]},
        "ui-mobile/ui-report.json": {"score": 90, "passed": False,
                                     "issues": ["겹침", "가로스크롤"]},
        "code-agent/code-report.json": {"static": {"findings": ["f1"]},
                                        "work_list": [1, 2],
                                        "panel_calls": [], "patch_ready": False},
        "code-agent/patch.json": {},
        "api-probe/probe-report.json": {
            "up": 8, "total": 8, "latency_ms": {"median": 10, "max": 20},
            "slow": [],
            "results": surface + [
                {"name": "autoheal-tool", "ok": True},
                {"name": "memory-hub", "ok": True, "expect_found": True},
                {"name": "slots-tool", "ok": True}]},
    }
    monkeypatch.setattr(agg, "load", lambda p, default=None: data.get(str(p), default))

    agg.main()

    report = json.loads((tmp_path / "final-report.json").read_text(encoding="utf-8"))
    assert report["publish"] == {"ok": False,
                                 "skipped": "publish=false for this dispatch"}
    assert report["matilda"] == {"skipped": "secrets.EXT_MCP_TOKEN is not set"}
    assert report["governor"]["verdict"] == "healthy"
    assert report["regression"]["ok"] is True
    # UI 이슈는 중복 제거 후 정렬된다.
    assert report["ui"]["issues"] == ["가로스크롤", "겹침"]
    assert report["ui"]["passed"] is False
    assert report["probe"]["down"] == []
    md = (tmp_path / "final-report.md").read_text(encoding="utf-8")
    assert "판정: **healthy**" in md
    assert (tmp_path / "governor-report.json").is_file()
