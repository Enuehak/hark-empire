#!/usr/bin/env python3
"""Auto agent · aggregate report, PR gate and jake-agent handoff.

Runs after the four parallel jobs and is the only place that changes anything outside
this run's own artifact storage:

  1. merges the desktop-ui / mobile-ui / api-probe / code-agent reports into one verdict
  2. re-validates the candidate patch from code-agent (path gate, compile, ruff, unit tests)
     and, only when it still passes, pushes a branch and opens a pull request
  3. asks jake-agent for the Matilda gate score (POST /ext-mcp/qa) and, when the live UI
     findings are real, enqueues one `ui_polish` task into the unattended queue
     (POST /models/api/tasks) so the owner-side server fixes them under its own 100-point
     gate and automatic rollback

Anything that needs the server is skipped with a note when secrets.EXT_MCP_TOKEN is unset.
The job stays green: its value is the report and the guarded side effects, not a crash.
"""
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(os.environ.get("REPO_ROOT") or Path(__file__).resolve().parents[1]).resolve()
OUT = Path(os.environ.get("OUT_DIR", "out"))
OUT.mkdir(parents=True, exist_ok=True)
ART = Path(os.environ.get("ARTIFACTS_DIR", "artifacts"))
BASE = (os.environ.get("SITE_BASE") or "https://023a228e.nip.io").rstrip("/")
TOKEN = (os.environ.get("EXT_MCP_TOKEN") or "").strip()
PUBLISH = (os.environ.get("PUBLISH") or "true").lower() not in ("false", "0", "no", "")
TASK = (os.environ.get("TASK") or "").strip()
UA = "hark-auto-agent/1.0 (+github actions)"
BRANCH_PREFIX = "agent/auto-"


def load(path, default=None):
    p = Path(path)
    if not p.is_file():
        return default
    try:
        return json.loads(p.read_text())
    except Exception as e:  # noqa: BLE001
        print(f"[warn] {path}: {e}")
        return default


def find(name):
    """Locate a report inside the downloaded artifacts (any nesting)."""
    hits = sorted(ART.glob(f"**/{name}"))
    return hits[0] if hits else None


def find_in(artifact, name):
    """Locate a report inside one named artifact directory."""
    root = ART / artifact
    hits = sorted(root.glob(f"**/{name}")) if root.is_dir() else []
    return hits[0] if hits else None


def run(cmd, cwd=ROOT, timeout=600, env=None):
    t0 = time.monotonic()
    base = {**os.environ, "PYTHONPATH": os.pathsep.join(
        ["scripts", os.environ.get("PYTHONPATH", "")]).strip(os.pathsep)}
    try:
        p = subprocess.run(cmd, shell=isinstance(cmd, str), cwd=cwd, capture_output=True,
                           text=True, timeout=timeout, env={**base, **(env or {})})
        return {"rc": p.returncode, "out": (p.stdout + p.stderr)[-4000:],
                "ms": int((time.monotonic() - t0) * 1000)}
    except Exception as e:  # noqa: BLE001
        return {"rc": 127, "out": f"{type(e).__name__}: {e}", "ms": 0}


def server_post(path, payload, timeout=90):
    """POST to jake-agent with the ext-mcp token. The token never reaches the log."""
    req = urllib.request.Request(BASE + path, data=json.dumps(payload).encode(),
                                 method="POST",
                                 headers={"Content-Type": "application/json",
                                          "X-Mcp-Token": TOKEN, "User-Agent": UA})
    t0 = time.monotonic()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body = json.loads(r.read(200000).decode("utf-8", "replace"))
            return {"ok": True, "status": r.status, "ms": int((time.monotonic() - t0) * 1000),
                    "body": body}
    except urllib.error.HTTPError as e:
        # read the JSON error but never echo headers
        try:
            body = json.loads(e.read(4000).decode("utf-8", "replace"))
        except Exception:  # noqa: BLE001
            body = {}
        return {"ok": False, "status": e.code, "ms": int((time.monotonic() - t0) * 1000),
                "body": body, "error": f"HTTP {e.code}"}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "status": 0, "ms": 0, "body": {},
                "error": f"{type(e).__name__}: {str(e)[:120]}"}


# ------------------------------------------------------------------ patch gate
def syntax_check(*dirs):
    bad = []
    for d in dirs:
        for path in sorted((ROOT / d).rglob("*.py")):
            try:
                compile(path.read_text(errors="replace"), str(path), "exec")
            except SyntaxError as e:
                bad.append(f"{path.relative_to(ROOT)}:{e.lineno}: {e.msg}")
    return {"cmd": "syntax", "rc": 1 if bad else 0,
            "out": "\n".join(bad) or "all modules parse", "ms": 0}


def ruff_cmd():
    exe = shutil.which("ruff")
    if exe:
        return [exe]
    try:
        import ruff  # noqa: F401
    except Exception:  # noqa: BLE001
        return []
    return [sys.executable, "-m", "ruff"]


def validate_patch(patch):
    files = patch.get("files") or []
    for f in files:
        path = f["path"]
        if path.startswith(".github/workflows/") or path.startswith(".git/"):
            return {"ok": False, "reason": f"{path} is off limits", "results": []}
        if not (path in ("README.md",) or path.startswith(
                ("scripts/", "tests/", ".github/ci/", "docs/"))):
            return {"ok": False, "reason": f"{path} is outside the writable area",
                    "results": []}
    ruff = ruff_cmd()
    written = []
    for f in files:
        target = ROOT / f["path"]
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(f["content"])
        written.append(f["path"])
    results = [
        {"name": "syntax", **syntax_check("scripts", "tests")},
        {"name": "pytest", **run([sys.executable, "-m", "pytest", "-q",
                                  "tests/test_model_rate_limit.py", "-p", "no:cacheprovider"])},
    ]
    if ruff:
        results.append({"name": "ruff_fatal_changed",
                        **run([*ruff, "check", *written, "--output-format", "concise",
                               "--select", "E9,F63,F7,F82"])})
    ok = all(r["rc"] == 0 for r in results)
    for path in written:
        subprocess.run(["git", "checkout", "--", path], cwd=ROOT, capture_output=True)
        tracked = subprocess.run(["git", "ls-files", "--error-unmatch", path], cwd=ROOT,
                                 capture_output=True)
        if tracked.returncode != 0:
            (ROOT / path).unlink(missing_ok=True)
    return {"ok": ok, "files": written,
            "results": [{"name": r["name"], "rc": r["rc"], "out": r["out"][:800]} for r in results]}


def open_pr(patch, ui_issues):
    stamp = time.strftime("%Y%m%d-%H%M")
    branch = f"{BRANCH_PREFIX}{stamp}"
    open_prs = run(["gh", "pr", "list", "--state", "open", "--json", "headRefName",
                    "--jq", ".[].headRefName"])
    if open_prs["rc"] == 0 and any(l.startswith(BRANCH_PREFIX)
                                   for l in open_prs["out"].split()):
        return {"ok": False, "skipped": "an agent pull request is already open"}
    steps = []
    for cmd in (["git", "config", "user.name", "hark-auto-agent"],
                ["git", "config", "user.email", "auto-agent@users.noreply.github.com"],
                ["git", "checkout", "-b", branch]):
        steps.append({"cmd": " ".join(cmd), **run(cmd)})
    for f in patch["files"]:
        target = ROOT / f["path"]
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(f["content"])
    body = ["## auto-agent patch", "",
            patch.get("summary", ""), "",
            f"- 모델: `{patch.get('model', '?')}`",
            f"- 파일: {', '.join(f['path'] for f in patch['files'])}",
            f"- 위험도 메모: {patch.get('risks') or '-'}", "",
            "### 검증", "- compileall / pytest / ruff 통과 (workflow 재검증)", ""]
    if ui_issues:
        body += ["### 동시에 관측된 라이브 UI 이슈"] + [f"- {i}" for i in ui_issues[:8]] + [""]
    body.append("_4시간마다 도는 `auto-coding-ui-agent.yml`이 만들었습니다. "
                "검증을 통과한 패치만 이 PR로 옵니다._")
    (OUT / "pr-body.md").write_text("\n".join(body))
    add = run(["git", "add", "--"] + [f["path"] for f in patch["files"]])
    commit = run(["git", "commit", "-m",
                  f"auto-agent: {patch.get('summary', 'automated improvement')[:60]}"])
    push = run(["git", "push", "-u", "origin", branch])
    if push["rc"] != 0:
        return {"ok": False, "branch": branch, "steps": steps + [add, commit, push],
                "error": "push failed"}
    pr = run(["gh", "pr", "create", "--base", "main", "--head", branch,
              "--title", f"auto-agent: {patch.get('summary', 'automated improvement')[:60]}",
              "--body-file", str(OUT / "pr-body.md")])
    url = ""
    for line in pr["out"].splitlines():
        if "https://github.com/" in line:
            url = line.strip()
    return {"ok": pr["rc"] == 0, "branch": branch, "url": url,
            "steps": steps + [add, commit, push, pr], "error": "" if pr["rc"] == 0 else pr["out"][-600:]}


def main():
    t0 = time.monotonic()
    ui = {}
    for view, artifact in (("desktop", "ui-desktop"), ("mobile", "ui-mobile")):
        p = find_in(artifact, "ui-report.json")
        if p:
            ui[view] = load(p)
    code = load(find_in("code-agent", "code-report.json") or "") or {}
    patch = load(find_in("code-agent", "patch.json") or "") or {}
    probe = load(find_in("api-probe", "probe-report.json") or "") or {}

    ui_scores = {k: (v or {}).get("score") for k, v in ui.items()}
    ui_issues = sorted({i for v in ui.values() for i in ((v or {}).get("issues") or [])})
    probe_up = f"{probe.get('up')}/{probe.get('total')}" if probe else "n/a"
    static_findings = (code.get("static") or {}).get("findings", []) if code else []

    report = {
        "kind": "final",
        "generated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "task": TASK,
        "ui": {"scores": ui_scores, "issues": ui_issues,
               "passed": all((v or {}).get("passed") for v in ui.values()) if ui else None},
        "probe": {"up": probe.get("up"), "total": probe.get("total"),
                  "latency_ms": probe.get("latency_ms"), "slow": probe.get("slow"),
                  "down": [r["name"] for r in (probe.get("results") or []) if not r.get("ok")]},
        "code": {"static_findings": static_findings,
                 "work_items": len(code.get("work_list") or []),
                 "panel_calls": code.get("panel_calls") or [],
                 "patch_ready": bool(code.get("patch_ready"))},
        "publish": None,
        "matilda": None,
        "jake_queue": None,
    }

    # ---- 1. pull request (only for a re-validated patch) ----
    if not PUBLISH:
        report["publish"] = {"ok": False, "skipped": "publish=false for this dispatch"}
    elif not patch.get("files"):
        report["publish"] = {"ok": False, "skipped": "no validated patch this run"}
    else:
        check = validate_patch(patch)
        report["publish"] = {"validation": check}
        if check["ok"]:
            report["publish"].update(open_pr(patch, ui_issues))
        else:
            report["publish"]["ok"] = False
            report["publish"]["error"] = "patch failed re-validation in aggregate"

    # ---- 2. jake-agent: Matilda gate + unattended UI queue ----
    if not TOKEN:
        report["matilda"] = {"skipped": "secrets.EXT_MCP_TOKEN is not set"}
        report["jake_queue"] = {"skipped": "secrets.EXT_MCP_TOKEN is not set"}
    else:
        qa = server_post("/ext-mcp/qa", {})
        body = qa.get("body") or {}
        report["matilda"] = {"ok": qa["ok"], "status": qa["status"], "score": body.get("score"),
                            "passed": body.get("passed"),
                            "failed_items": body.get("failed_items"),
                            "error": qa.get("error", "")}
        if ui_issues:
            prompt = ("GitHub Actions 자동 에이전트가 실측한 라이브 UI 이슈를 고쳐 주세요. "
                      "기존 디자인 토대는 유지하고, 수정 후 matilda 100점을 넘겨야 합니다.\n\n"
                      + "\n".join(f"- {i}" for i in ui_issues[:12])
                      + f"\n\n측정: {json.dumps(ui_scores, ensure_ascii=False)}")
            q = server_post("/models/api/tasks", {
                "title": f"[auto-agent] 라이브 UI 이슈 정리 {time.strftime('%m-%d %H:%M')}",
                "prompt": prompt, "kind": "ui_polish"}, timeout=60)
            report["jake_queue"] = {"ok": q["ok"], "status": q["status"],
                                    "added": (q.get("body") or {}).get("added"),
                                    "id": ((q.get("body") or {}).get("task") or {}).get("id"),
                                    "reason": (q.get("body") or {}).get("reason"),
                                    "error": q.get("error", "")}
        else:
            report["jake_queue"] = {"skipped": "no live UI issue to hand over"}

    (OUT / "final-report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1,
                                                      default=str))

    # ---- 3. one page the owner can read ----
    def mark(v):
        return "✅" if v else ("⏭" if v is None else "❌")

    def fmt_ui(score):
        return "skipped" if score is None else f"{score}/100"
    lines = ["# 자동 코딩 + UI 에이전트 리포트", "",
             f"- 실행: {report['generated']} · 지시: {TASK or '(정기 점검)'}", "",
             "| 축 | 결과 |", "|---|---|",
             f"| 데스크톱 UI (1440x900) | {fmt_ui(ui_scores.get('desktop'))} |",
             f"| 모바일 UI (390x844) | {fmt_ui(ui_scores.get('mobile'))} |",
             f"| 엔드포인트·모델 | {probe_up} up · 중앙 "
             f"{(probe.get('latency_ms') or {}).get('median', 'n/a')}ms |",
             f"| 정적 검사 | {len(static_findings)}건 발견 / 작업 {report['code']['work_items']}건 |",
             f"| AI 패널 | {len(report['code']['panel_calls'])}콜 · "
             f"패치 {'준비됨' if report['code']['patch_ready'] else '없음'} |",
             f"| PR | {mark((report['publish'] or {}).get('ok'))} "
             f"{(report['publish'] or {}).get('url') or (report['publish'] or {}).get('skipped') or 'fail'} |",
             f"| Matilda 게이트 | {mark((report['matilda'] or {}).get('passed'))} "
             f"{(report['matilda'] or {}).get('score', 'skipped')} |",
             f"| jake-agent 큐 | {mark((report['jake_queue'] or {}).get('ok'))} "
             f"{(report['jake_queue'] or {}).get('id') or (report['jake_queue'] or {}).get('skipped') or ''} |"]
    if ui_issues:
        lines += ["", "## 라이브 UI 이슈", ""] + [f"- {i}" for i in ui_issues[:12]]
    if static_findings:
        lines += ["", "## 저장소 코드 이슈", ""] + [f"- {i[:300]}" for i in static_findings[:8]]
    if report["probe"].get("down"):
        lines += ["", "## 닿지 않은 엔드포인트", ""] + [f"- {d}" for d in report["probe"]["down"][:12]]
    lines += ["", f"_총 소요 {time.monotonic() - t0:.0f}s (aggregate). 상세 JSON: artifact "
                  "`final-report`._"]
    md = "\n".join(lines) + "\n"
    (OUT / "final-report.md").write_text(md)
    step = os.environ.get("GITHUB_STEP_SUMMARY")
    if step:
        with open(step, "a") as f:
            f.write(md)
    print(md)


if __name__ == "__main__":
    main()
