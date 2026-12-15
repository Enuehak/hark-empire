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
sys.path.insert(0, str(ROOT / "scripts"))
import patch_guard

OUT = Path(os.environ.get("OUT_DIR", "out"))
OUT.mkdir(parents=True, exist_ok=True)
ART = Path(os.environ.get("ARTIFACTS_DIR", "artifacts"))
BASE = (os.environ.get("SITE_BASE") or "https://jakebot.v6.army").rstrip("/")
TOKEN = (os.environ.get("EXT_MCP_TOKEN") or "").strip()
# The label jake-agent's governor_sync polls for. No secret, no token: the repo itself is
# the hand-off channel, and only a patch that passed this job's gate can carry the label.
LABEL = (os.environ.get("PR_LABEL") or "auto-govern").strip()
GOVERNED_SURFACES = ["home", "workers-ui", "workers-api", "pulse-api", "mc-status"]
PUBLISH = (os.environ.get("PUBLISH") or "true").lower() not in ("false", "0", "no", "")
TASK = (os.environ.get("TASK") or "").strip()
AUDIT = (os.environ.get("AUDIT_PANEL") or "1").lower() not in ("false", "0", "no", "")
UA = "hark-auto-agent/1.0 (+github actions)"
BRANCH_PREFIX = "agent/auto-"


def load(path, default=None):
    p = Path(path) if path else None
    if p is None or not p.is_file():
        return default
    try:
        return json.loads(p.read_text())
    except Exception as e:  # noqa: BLE001
        print(f"[warn] {path}: {type(e).__name__}: {e}")
        return default


def as_dict(value) -> dict:
    """리포트 JSON 의 최상위가 객체가 아니면 빈 객체로 — 이후 .get 호출이 죽지 않게."""
    return value if isinstance(value, dict) else {}


def load_report(artifact: str, name: str) -> dict:
    """아티팩트 폴더 안의 리포트 한 장. 없거나 형식이 틀리면 빈 dict."""
    path = find_in(artifact, name)
    return as_dict(load(path)) if path else {}


def find(name):
    """Locate a report inside the downloaded artifacts (any nesting)."""
    try:
        hits = sorted(ART.glob(f"**/{name}"))
    except OSError:
        return None
    return hits[0] if hits else None


def find_in(artifact, name):
    """Locate a report inside one named artifact directory."""
    root = ART / artifact
    if not root.is_dir():
        return None
    try:
        hits = sorted(root.glob(f"**/{name}"))
    except OSError:
        return None
    return hits[0] if hits else None


def run(cmd, cwd=ROOT, timeout=600, env=None, isolated=False):
    t0 = time.monotonic()
    base = {**os.environ, "PYTHONPATH": os.pathsep.join(
        ["scripts", os.environ.get("PYTHONPATH", "")]).strip(os.pathsep)}
    try:
        p = patch_guard.run_group(
            cmd, shell=isinstance(cmd, str), cwd=cwd, timeout=timeout,
            env=env if isolated else {**base, **(env or {})})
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
# agent_code 의 게이트와 같은 구역·같은 규칙. 경로 해석은 patch_guard 한 곳에서만 한다.
ALLOWED_PREFIX = ("scripts/", "tests/", ".github/ci/", "docs/")
ALLOWED_FILES = ("README.md",)
SUITE = [sys.executable, "-m", "pytest", "-q", "tests", "--ignore=tests/test_e2e.py",
         "-p", "no:cacheprovider"]
SECRET_PATTERNS = (
    r"ghp_[A-Za-z0-9]{20,}", r"github_pat_[A-Za-z0-9_]{20,}", r"\bsk-[A-Za-z0-9]{20,}",
    r"\bAKIA[0-9A-Z]{16}\b", r"-----BEGIN [A-Z ]*PRIVATE KEY-----",
    r"(?i)\b(password|passwd|secret|api[_-]?key)\s*[:=]\s*[\"'][^\"']{12,}",
)


def syntax_check(*dirs, root=None):
    root = root or ROOT
    bad = []
    for d in dirs:
        for path in sorted((root / d).rglob("*.py")):
            try:
                compile(path.read_text(errors="replace"), str(path), "exec")
            except SyntaxError as e:
                bad.append(f"{path.relative_to(root)}:{e.lineno}: {e.msg}")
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


def restore_worktree(paths):
    """되돌린 경로 목록. 추적되지 않는 새 파일은 지우고, 새로 생긴 빈 폴더도 걷어낸다."""
    restored, leftover = [], []
    for path in paths:
        subprocess.run(["git", "checkout", "--", path], cwd=ROOT, check=False, capture_output=True)
        tracked = subprocess.run(["git", "ls-files", "--error-unmatch", path], cwd=ROOT,
                                 check=False, capture_output=True)
        if tracked.returncode != 0:
            target = patch_guard.resolve_within(ROOT, path)
            try:
                (target or (ROOT / path)).unlink(missing_ok=True)
            except OSError:
                leftover.append(path)
                continue
            _prune_empty_dirs((target or (ROOT / path)).parent)
        restored.append(path)
    return {"restored": restored, "leftover": leftover}


def _prune_empty_dirs(start, stop=None) -> None:
    """패치가 만든 빈 디렉터리를 저장소 뿌리까지만 거슬러 올라가며 지운다."""
    stop = Path(stop or ROOT).resolve()
    current = Path(start).resolve()
    while current != stop and stop in current.parents:
        try:
            current.rmdir()
        except OSError:
            return
        current = current.parent


def suite_command() -> list:
    """전체 테스트 모음 명령.

    단위 테스트 안에서 이 게이트를 부르면(`PYTEST_CURRENT_TEST`) 스스로를 다시 돌리게 되어
    무한 중첩이 되므로, 그때는 좁은 단위 파일만 쓴다. CI 실제 실행에서는 전체 모음이다.
    """
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return [sys.executable, "-m", "pytest", "-q", "tests/test_model_rate_limit.py",
                "-p", "no:cacheprovider"]
    return list(SUITE)


def validate_patch(patch, *, publishing=False, code_report=None):
    """재검증: 경로·크기·비밀값 → 컴파일 → 전체 테스트 모음 → 변경 파일 lint.

    코드 에이전트의 1차 게이트를 믿지 않는다. 여기서는 전체 테스트 모음(tests/, e2e 제외)을
    돌리기 때문에 다른 모듈을 깨는 패치도 PR 직전에 걸린다. 반려할 때는 reason 에 어느
    검사가 왜 실패했는지를 남긴다 — 조용한 "검증 실패"는 다음 AI가 재현할 수 없다.
    """
    raw = patch.get("files") if isinstance(patch, dict) else None
    offlimits = [p for p in (patch_guard.normalize_repo_path(item.get("path"))
                             for item in (raw if isinstance(raw, list) else [])
                             if isinstance(item, dict))
                 if p and p.startswith((".github/workflows/", ".git/"))]
    if offlimits:
        return {"ok": False, "reason": "; ".join(f"{p} is off limits" for p in offlimits)[:600],
                "problems": offlimits, "files": [], "results": []}
    accepted, problems = patch_guard.check_files(
        raw, prefixes=ALLOWED_PREFIX, files=ALLOWED_FILES, secret_patterns=SECRET_PATTERNS)
    if problems:
        return {"ok": False, "reason": "rejected before running: " + "; ".join(problems)[:600],
                "problems": problems, "files": [], "results": []}

    problems = patch_guard.edit_problems(ROOT, accepted, require_tests=publishing)
    if publishing and (not isinstance(patch.get("summary"), str) or not patch["summary"].strip()):
        problems.append("missing patch summary")
    if publishing and not approved_patch(code_report or {}, patch):
        problems.append("missing or mismatched code-agent approval")
    if problems:
        return {"ok": False, "reason": "; ".join(problems)[:600], "problems": problems,
                "files": [], "results": []}
    written = [entry["path"] for entry in accepted]
    results = patch_guard.verify(ROOT, accepted, run=run, syntax_check=syntax_check,
                                 ruff=ruff_cmd(), suite=suite_command(), suite_name="pytest")
    cleanup = {"restored": written, "leftover": []}
    failed = [f"{r['name']} (rc={r['rc']})" for r in results if r["rc"] != 0]
    ok = not failed
    return {"ok": ok,
            "reason": "" if ok else "failed checks: " + ", ".join(failed),
            "failed_checks": [r["name"] for r in results if r["rc"] != 0],
            "files": written, "cleanup": cleanup,
            "results": [{"name": r["name"], "rc": r["rc"], "out": r["out"][:800]}
                        for r in results]}


def ensure_label():
    """Create the label once; `--force` makes a repeat run idempotent."""
    return run(["gh", "label", "create", LABEL, "--color", "1D76DB",
                "--description", "jake-agent 자율통치 루프가 검증 후 올린 PR (governor_sync가 수거)",
                "--force"], timeout=120)


def open_ops_pr(audit):
    """감사 감점을 govern/ops-requests/*.json 으로 커밋해 auto-govern PR로 올린다.

    시크릿(EXT_MCP_TOKEN)이 없어도 서버까지 닿는 통로: PR은 라벨만 달고,
    jake-agent의 governor_sync가 읽어 task_runner 큐에 안전한 종류로 넣는다.
    """
    stamp = time.strftime("%Y%m%d-%H%M")
    branch = f"agent/audit-{stamp}"
    open_prs = run(["gh", "pr", "list", "--state", "open", "--label", LABEL,
                    "--json", "headRefName", "--jq", ".[].headRefName"])
    if open_prs["rc"] == 0 and open_prs["out"].strip():
        return {"ok": False, "skipped": "an auto-govern pull request is already open"}
    labelled = ensure_label().get("rc") == 0
    rel = f"govern/ops-requests/{stamp}.json"
    target = ROOT / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = {"version": 1, "source": "blind-audit-panel", "generated": audit.get("generated"),
               "median": audit.get("median"), "panel": audit.get("panel_ok"),
               "actions": audit.get("actions") or []}
    target.write_text(json.dumps(payload, ensure_ascii=False, indent=1))
    doc = ROOT / "docs" / "audit" / f"{stamp}.md"
    doc.parent.mkdir(parents=True, exist_ok=True)
    doc.write_text("\n".join(["# 블라인드 이종 AI 감사", "",
                              f"- 중앙값: {audit.get('median')}/100 · 패널 {audit.get('panel_ok')}종",
                              f"- 판정: {json.dumps(audit.get('verdicts'), ensure_ascii=False)}", "",
                              "## 감점", ""] + [f"- {d['item']}: {d['why']} → {d['fix']}"
                                                for d in (audit.get("deductions") or [])]) + "\n")
    for cmd in (["git", "config", "user.name", "hark-auto-agent"],
                ["git", "config", "user.email", "auto-agent@users.noreply.github.com"],
                ["git", "checkout", "-b", branch]):
        run(cmd)
    add = run(["git", "add", "--", rel, str(doc.relative_to(ROOT))])
    commit = run(["git", "commit", "-m",
                  (f"audit: blind panel {audit.get('median')}/100 with "
                  f"{len(audit.get('deductions') or [])} deductions")])
    push = run(["git", "push", "-u", "origin", branch])
    if add["rc"] != 0 or commit["rc"] != 0 or push["rc"] != 0:
        return {"ok": False, "branch": branch, "error": "commit/push failed",
                "detail": (commit["out"] + push["out"])[-500:]}
    body = ["## 블라인드 이종 AI 감사 → 개선 큐", "",
            f"- 중앙값 **{audit.get('median')}/100** · 패널 {audit.get('panel_ok')}종 (블라인드)",
            "- 요청: `" + rel + "`", "", "### 감점", ""] + \
           [f"- **{d['item']}** — {d['why']} → {d['fix']}" for d in (audit.get("deductions") or [])[:8]] + \
           ["", ("_jake-agent의 `governor_sync`가 이 PR을 읽어 matilda 100점 확인 뒤 "
                "task_runner 개선 큐에 넣습니다._")]
    (OUT / "ops-pr-body.md").write_text("\n".join(body) + "\n")
    pr_cmd = ["gh", "pr", "create", "--base", "main", "--head", branch,
              "--title", f"audit: 이종 AI 감사 {audit.get('median')}/100 — 감점 정리 요청",
              "--body-file", str(OUT / "ops-pr-body.md")]
    if labelled:
        pr_cmd += ["--label", LABEL]
    pr = run(pr_cmd)
    url = next((l.strip() for l in pr["out"].splitlines() if "https://github.com/" in l), "")
    return {"ok": pr["rc"] == 0, "branch": branch, "url": url, "request": rel,
            "labelled": labelled}


def safe_files(patch) -> list:
    """발행 직전 한 번 더 추리는 파일 목록 — 허용 구역 밖·저장소 밖·빈 내용은 버린다."""
    if not isinstance(patch, dict):
        return []
    out = []
    for item in patch.get("files") or []:
        if not isinstance(item, dict):
            continue
        path = patch_guard.normalize_repo_path(item.get("path"))
        content = item.get("content")
        if path is None or not isinstance(content, str) or not content.strip():
            continue
        if path.startswith((".github/workflows/", ".git/")):
            continue
        if not patch_guard.is_allowed(path, ALLOWED_PREFIX, ALLOWED_FILES):
            continue
        if patch_guard.resolve_within(ROOT, path) is None:
            continue
        out.append({"path": path, "content": content})
    return out


def approved_patch(code, patch):
    report = code.get("patch")
    return (code.get("patch_ready") is True and isinstance(report, dict)
            and report.get("sha256") == patch_guard.patch_digest(patch))


def open_pr(patch, ui_issues):
    files = safe_files(patch)
    if not files:
        return {"ok": False, "error": "no file in the patch may be published"}
    stamp = time.strftime("%Y%m%d-%H%M")
    branch = f"{BRANCH_PREFIX}{stamp}"
    open_prs = run(["gh", "pr", "list", "--state", "open", "--json", "headRefName",
                    "--jq", ".[].headRefName"])
    if open_prs["rc"] == 0 and any(l.startswith(BRANCH_PREFIX)
                                   for l in open_prs["out"].split()):
        return {"ok": False, "skipped": "an agent pull request is already open"}
    if len(files) != len(patch["files"]) or patch_guard.edit_problems(ROOT, files, require_tests=True):
        return {"ok": False, "error": "patch changed or would overwrite existing work"}
    labelled = ensure_label().get("rc") == 0
    steps = []
    for cmd in (["git", "config", "user.name", "hark-auto-agent"],
                ["git", "config", "user.email", "auto-agent@users.noreply.github.com"],
                ["git", "checkout", "-b", branch]):
        steps.append({"cmd": " ".join(cmd), **run(cmd)})
        if steps[-1]["rc"]:
            return {"ok": False, "error": "branch setup failed", "steps": steps}
    for f in files:
        target = patch_guard.resolve_within(ROOT, f["path"])
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(f["content"])
    body = ["## auto-agent patch", "",
            patch.get("summary", ""), "",
            f"- 모델: `{patch.get('model', '?')}`",
            f"- 파일: {', '.join(f['path'] for f in files)}",
            f"- 위험도 메모: {patch.get('risks') or '-'}", "",
            "### 검증", "- compileall / pytest / ruff 통과 (workflow 재검증)", ""]
    if ui_issues:
        body += ["### 동시에 관측된 라이브 UI 이슈"] + [f"- {i}" for i in ui_issues[:8]] + [""]
    body.append(f"_2시간마다 도는 `auto-coding-ui-agent.yml`이 만들었습니다. "
                f"검증을 통과한 패치만 `{LABEL}` 라벨로 이 PR에 옵니다._")
    (OUT / "pr-body.md").write_text("\n".join(body))
    add = run(["git", "add", "--"] + [f["path"] for f in files])
    if add["rc"]:
        return {"ok": False, "error": "staging failed", "steps": steps + [add]}
    commit = run(["git", "commit", "-m",
                  f"auto-agent: {patch.get('summary', 'automated improvement')[:60]}"])
    if commit["rc"]:
        return {"ok": False, "error": "commit failed", "steps": steps + [add, commit]}
    push = run(["git", "push", "-u", "origin", branch])
    if push["rc"] != 0:
        return {"ok": False, "branch": branch, "steps": steps + [add, commit, push],
                "error": "push failed"}
    pr_cmd = ["gh", "pr", "create", "--base", "main", "--head", branch,
              "--title", f"auto-agent: {patch.get('summary', 'automated improvement')[:60]}",
              "--body-file", str(OUT / "pr-body.md")]
    if labelled:
        pr_cmd += ["--label", LABEL]
    pr = run(pr_cmd)
    url = ""
    for line in pr["out"].splitlines():
        if "https://github.com/" in line:
            url = line.strip()
    return {"ok": pr["rc"] == 0, "branch": branch, "url": url, "labelled": labelled,
            "steps": steps + [add, commit, push, pr], "error": "" if pr["rc"] == 0 else pr["out"][-600:]}


def main():
    t0 = time.monotonic()
    OUT.mkdir(parents=True, exist_ok=True)   # OUT_DIR 를 바꾼 실행에서도 리포트를 잃지 않게
    ui = {}
    for view, artifact in (("desktop", "ui-desktop"), ("mobile", "ui-mobile")):
        report = load_report(artifact, "ui-report.json")
        if report:
            ui[view] = report
    code = load_report("code-agent", "code-report.json")
    patch = load_report("code-agent", "patch.json")
    probe = load_report("api-probe", "probe-report.json")

    audit = {}
    # 부분 측정(예: mode=audit → 프로브·UI 한쪽 누락)으로는 감사·감점 PR을 만들지 않는다.
    complete = bool(probe.get("results")) and bool(ui)
    if AUDIT and not complete:
        audit = {"kind": "blind-audit", "skipped": "incomplete measurement set (probe or ui missing)"}
    elif AUDIT:
        try:
            import agent_audit
            audit = as_dict(agent_audit.run_audit(ui, probe))
        except Exception as e:  # noqa: BLE001 - the audit never breaks the run
            audit = {"kind": "blind-audit", "error": f"{type(e).__name__}: {str(e)[:200]}"}

    ui_scores = {k: (v or {}).get("score") for k, v in ui.items()}
    ui_issues = sorted({i for v in ui.values() for i in ((v or {}).get("issues") or [])})
    probe_up = f"{probe.get('up')}/{probe.get('total')}" if probe else "n/a"
    static = code.get("static") if isinstance(code.get("static"), dict) else {}
    static_findings = static.get("findings") if isinstance(static.get("findings"), list) else []
    probe_rows = [r for r in (probe.get("results") or []) if isinstance(r, dict)]

    # 외부 통치자의 진단: 이름 붙인 5개 표면을 한 표로 모은다.
    by_name = {r.get("name"): r for r in probe_rows}
    slow_eps = [r.get("name") for r in probe_rows
                if r.get("kind") == "http" and r.get("within_budget") is False
                and not str(r.get("name", "")).startswith("gh:")]
    regression = {
        "tool_execution": bool((by_name.get("autoheal-tool") or {}).get("ok")),
        "memory_recall": bool((by_name.get("memory-hub") or {}).get("expect_found")),
        "slot_tools": bool((by_name.get("slots-tool") or {}).get("ok")),
        "latency_median_ms": (probe.get("latency_ms") or {}).get("median"),
        "latency_max_ms": (probe.get("latency_ms") or {}).get("max"),
        "over_budget": slow_eps[:10],
    }
    regression["ok"] = (regression["tool_execution"] and regression["memory_recall"]
                        and regression["slot_tools"] and not slow_eps)
    governor = {
        "schedule": "every 2h (cron) or dispatched by jake-agent/governor_sync",
        "base": BASE,
        "label": LABEL,
        "surfaces": [{"name": n,
                      "ok": (by_name.get(n) or {}).get("ok"),
                      "status": (by_name.get(n) or {}).get("status"),
                      "ms": (by_name.get(n) or {}).get("ms"),
                      "url": (by_name.get(n) or {}).get("url")} for n in GOVERNED_SURFACES],
        "ui": ui_scores,
        "verdict": ("healthy" if all((by_name.get(n) or {}).get("ok")
                                     for n in GOVERNED_SURFACES) else "degraded"),
    }

    report = {
        "kind": "final",
        "governor": governor,
        "regression": regression,
        "generated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "task": TASK,
        "ui": {"scores": ui_scores, "issues": ui_issues,
               "passed": all((v or {}).get("passed") for v in ui.values()) if ui else None},
        "probe": {"up": probe.get("up"), "total": probe.get("total"),
                  "latency_ms": probe.get("latency_ms"), "slow": probe.get("slow"),
                  "down": [r.get("name") for r in probe_rows if not r.get("ok")]},
        "audit": {k: audit.get(k) for k in ("median", "min", "max", "panel_ok",
                                            "deductions", "verdicts", "error")},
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
        check = validate_patch(patch, publishing=True, code_report=code)
        report["publish"] = {"validation": check}
        if check["ok"]:
            report["publish"].update(open_pr(patch, ui_issues))
        else:
            report["publish"]["ok"] = False
            report["publish"]["error"] = ("patch failed re-validation in aggregate"
                                           + (": " + check["reason"] if check.get("reason") else ""))
            report["publish"]["failed_checks"] = check.get("failed_checks") or []

    # ---- 1b. 감사 감점 → ops-request PR (시크릿 없이도 서버 큐까지 닿는 길)
    report["audit_publish"] = None
    if PUBLISH and audit.get("actions"):
        report["audit_publish"] = open_ops_pr(audit)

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

    (OUT / "governor-report.json").write_text(json.dumps(governor, ensure_ascii=False, indent=1,
                                                         default=str))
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
             (f"| 엔드포인트·모델 | {probe_up} up · 중앙 "
             f"{(probe.get('latency_ms') or {}).get('median', 'n/a')}ms |"),
             f"| 정적 검사 | {len(static_findings)}건 발견 / 작업 {report['code']['work_items']}건 |",
             (f"| AI 패널 | {len(report['code']['panel_calls'])}콜 · "
             f"패치 {'준비됨' if report['code']['patch_ready'] else '없음'} |"),
             (f"| PR | {mark((report['publish'] or {}).get('ok'))} "
             f"{(report['publish'] or {}).get('url') or (report['publish'] or {}).get('skipped') or 'fail'} |"),
             (f"| Matilda 게이트 | {mark((report['matilda'] or {}).get('passed'))} "
             f"{(report['matilda'] or {}).get('score', 'skipped')} |"),
             (f"| jake-agent 큐 | {mark((report['jake_queue'] or {}).get('ok'))} "
             f"{(report['jake_queue'] or {}).get('id') or (report['jake_queue'] or {}).get('skipped') or ''} |"),
             (f"| 이종 AI 감사 | {report.get('audit', {}).get('median') if not report.get('audit', {}).get('error') else 'n/a'}/100 "
             f"({report.get('audit', {}).get('panel_ok') or 0}종) |"),
             (f"| 감사→큐 PR | {mark((report.get('audit_publish') or {}).get('ok'))} "
             f"{(report.get('audit_publish') or {}).get('url') or (report.get('audit_publish') or {}).get('skipped') or '-'} |"),
             "", "### 자율통치 진단 (5개 표면)", "", "| 표면 | 상태 | 지연 |", "|---|---|---|"]
    for s in governor["surfaces"]:
        lines.append(f"| `{s['name']}` | {mark(s['ok'])} {s['status']} | {s['ms']}ms |")
    lines.append(f"\n- 판정: **{governor['verdict']}** · 서버 수거 라벨: `{LABEL}`")
    reg = report.get("regression") or {}
    lines += ["", "### 회귀 평가셋", "",
              (f"- 도구 실행: {'✅' if reg.get('tool_execution') else '❌'} · "
              f"기억 회수: {'✅' if reg.get('memory_recall') else '❌'} · "
              f"슬롯 도구: {'✅' if reg.get('slot_tools') else '❌'} · "
              f"지연 중앙 {reg.get('latency_median_ms')}ms / 최대 {reg.get('latency_max_ms')}ms")]
    if reg.get("over_budget"):
        lines.append("- 예산 초과: " + ", ".join(reg["over_budget"]))
    audit_r = report.get("audit") or {}
    if audit_r.get("error"):
        lines += ["", f"_이종 AI 감사 생략: {audit_r['error'][:120]}_"]
    elif audit_r.get("deductions"):
        lines += ["", "### 이종 AI 감사 감점", ""] + [
            f"- {d['item']} ({d.get('votes', '?')}) — {d['fix']}"
            for d in audit_r["deductions"][:6]]
    if ui_issues:
        lines += ["", "## 라이브 UI 이슈", ""] + capped_lines(ui_issues, cap=12)
    if static_findings:
        lines += ["", "## 저장소 코드 이슈", ""] + capped_lines([i[:300] for i in static_findings], cap=8)
    if report["probe"].get("down"):
        lines += ["", "## 닿지 않은 엔드포인트", ""] + [f"- {d}" for d in report["probe"]["down"][:12]]
    lines += ["", (f"_총 소요 {time.monotonic() - t0:.0f}s (aggregate). 상세 JSON: artifact "
                  "`final-report`._")]
    md = "\n".join(lines) + "\n"
    (OUT / "final-report.md").write_text(md)
    step = os.environ.get("GITHUB_STEP_SUMMARY")
    if step:
        with open(step, "a") as f:
            f.write(md)
    print(md)


# ---------------------------------------------------------- shard failure causes
_FAILURE_CAUSES = (
    ("timeout", ("timeout", "timed out", "타임아웃", "시간 초과")),
    ("network", ("connection", "dns", "econn", "network", "네트워크", "연결")),
    ("selector", ("selector", "not found", "no such element", "셀렉터", "요소 없음")),
)


def classify_failure(text):
    """Classify a shard failure message: timeout/network/selector/other.

    Pure and total: non-str or empty input is "other", never raises, so a
    malformed shard record cannot kill the aggregate report.
    """
    if not isinstance(text, str) or not text.strip():
        return "other"
    low = text.lower()
    for cause, needles in _FAILURE_CAUSES:
        if any(n in low for n in needles):
            return cause
    return "other"


def failure_cause_counts(records):
    """Count failure causes over shard records (dicts with error/detail)."""
    counts = {"timeout": 0, "network": 0, "selector": 0, "other": 0}
    try:
        iterator = iter(records or [])
    except TypeError:
        return counts
    for rec in iterator:
        if not isinstance(rec, dict) or rec.get("ok"):
            continue
        text = rec.get("error") or rec.get("detail") or ""
        counts[classify_failure(text)] += 1
    return counts


def down_names(records):
    """Names of not-ok probe records, de-duplicated in first-seen order.

    Pure and total: non-dict records and missing/blank/non-str names are
    skipped instead of raising, so a malformed probe entry cannot kill
    the aggregate report (unlike the inline ``r["name"]`` comprehension).
    """
    names = []
    seen = set()
    try:
        iterator = iter(records or [])
    except TypeError:
        return names
    for rec in iterator:
        if not isinstance(rec, dict) or rec.get("ok"):
            continue
        name = rec.get("name")
        if not isinstance(name, str) or not name.strip() or name in seen:
            continue
        seen.add(name)
        names.append(name)
    return names


def slowest_records(records, limit=3):
    """Slowest probe records as ``[{"name": ..., "ms": ...}]``, slowest first.

    Pure and total: non-dict records, missing/blank names and non-numeric
    (or boolean) ``ms`` values are skipped, never raises, so a malformed
    probe record cannot kill the aggregate report. Ties break by name so
    the ordering is deterministic across runs.
    """
    if isinstance(limit, bool) or not isinstance(limit, int):
        limit = 3
    if limit <= 0:
        return []
    rows = []
    try:
        iterator = iter(records or [])
    except TypeError:
        return rows
    for rec in iterator:
        if not isinstance(rec, dict):
            continue
        name, ms = rec.get("name"), rec.get("ms")
        if not isinstance(name, str) or not name.strip():
            continue
        if isinstance(ms, bool) or not isinstance(ms, (int, float)):
            continue
        if ms != ms or ms in (float("inf"), float("-inf")):  # noqa: PLR0124
            continue  # NaN/inf would poison the slowest-first ordering
        rows.append({"name": name, "ms": ms})
    rows.sort(key=lambda r: (-r["ms"], r["name"]))
    return rows[:limit]


def dominant_failure_cause(records):
    """Most frequent shard failure cause, or None when nothing failed.

    Pure and total: ties resolve in timeout/network/selector/other order
    (the insertion order of ``failure_cause_counts``), and malformed or
    empty input yields None instead of raising.
    """
    counts = failure_cause_counts(records)
    cause, top = max(counts.items(), key=lambda item: item[1])
    return cause if top else None


def retryable_failure_count(records):
    """Count failed shard records whose cause looks transient.

    Timeout and network failures are worth a retry; selector mismatches
    and unknown errors are not. Pure and total: non-dict records and
    successful records are skipped, never raises.
    """
    counts = failure_cause_counts(records)
    return counts["timeout"] + counts["network"]


def capped_lines(items, cap=8):
    """First ``cap`` items as markdown bullets, noting how many were cut."""
    items = list(items or [])
    lines = [f"- {item}" for item in items[:cap]]
    if len(items) > cap:
        lines.append(f"- … 외 {len(items) - cap}건 생략")
    return lines


def dominant_failure_cause(records):  # noqa: F811
    """Most common shard failure cause as ``(cause, count, share)``.

    Pure and total: returns ``None`` when there are no failures (including
    ``None``/empty/ok-only records). Ties keep the counts order
    (timeout, network, selector, other); ``share`` is count/total in (0, 1].
    """
    counts = failure_cause_counts(records)
    total = sum(counts.values())
    if not total:
        return None
    cause, count = max(counts.items(), key=lambda item: item[1])
    return (cause, count, count / total)


def finding_severity_tally(records):
    """Tally finding severities across shard records.

    Pure and total: non-dict records/findings and non-list ``findings``
    are skipped; a missing or unknown severity counts as ``warn``,
    mirroring ``swarm.finding`` coercion. Never raises on malformed
    input, so a bad shard record cannot kill the aggregate report.
    """
    tally = {"error": 0, "warn": 0, "info": 0, "total": 0}
    for rec in records or []:
        if not isinstance(rec, dict):
            continue
        findings = rec.get("findings")
        if not isinstance(findings, list):
            continue
        for item in findings:
            if not isinstance(item, dict):
                continue
            severity = item.get("severity")
            if severity not in ("error", "warn", "info"):
                severity = "warn"
            tally[severity] += 1
            tally["total"] += 1
    return tally


def failure_cause_top_1840(records):
    """Most frequent shard failure cause as ``(cause, count)``.

    Ties keep the timeout/network/selector/other order of
    ``failure_cause_counts``; returns ``(None, 0)`` when nothing failed.
    Pure and total: malformed records are ignored by the counter.
    """
    counts = failure_cause_counts(records)
    cause, count = max(counts.items(), key=lambda item: item[1])
    if not count:
        return (None, 0)
    return (cause, count)


def ok_ratio(records):
    """Share of dict records with a truthy ``ok`` (0.0-1.0).

    Pure and total: non-dict entries are ignored and an empty or
    missing input yields 0.0, so a malformed probe list cannot kill
    the aggregate report.
    """
    rows = [r for r in (records or []) if isinstance(r, dict)]
    if not rows:
        return 0.0
    return sum(1 for r in rows if r.get("ok")) / len(rows)


def latency_summary(records):
    """Count/min/median/max of latency values in shard/probe records.

    Pure and total: reads ``latency_ms`` (falling back to ``ms``) from
    dict records only, ignores bools, negatives, NaN/inf and non-numeric
    values, and never raises on malformed input. Empty input yields
    ``{"count": 0, "min": None, "median": None, "max": None}``.
    """
    values = []
    for rec in records or []:
        if not isinstance(rec, dict):
            continue
        value = rec.get("latency_ms", rec.get("ms"))
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            continue
        if value < 0 or value != value or value == float("inf"):  # noqa: PLR0124 - NaN check
            continue
        values.append(value)
    if not values:
        return {"count": 0, "min": None, "median": None, "max": None}
    values.sort()
    mid = len(values) // 2
    median = values[mid] if len(values) % 2 else (values[mid - 1] + values[mid]) / 2
    return {"count": len(values), "min": values[0],
            "median": median, "max": values[-1]}


def status_counts(results):
    """Count probe results by HTTP status class (2xx/3xx/4xx/5xx/unknown).

    Pure and total: non-dict records are skipped and a missing, bool or
    non-int ``status`` counts as ``unknown``, so a malformed probe record
    cannot kill the aggregate report. All five keys are always present.
    """
    counts = {"2xx": 0, "3xx": 0, "4xx": 0, "5xx": 0, "unknown": 0}
    for rec in results or []:
        if not isinstance(rec, dict):
            continue
        status = rec.get("status")
        if isinstance(status, bool) or not isinstance(status, int):
            counts["unknown"] += 1
        elif 200 <= status < 600:
            counts[f"{status // 100}xx"] += 1
        else:
            counts["unknown"] += 1
    return counts


def error_names(records):
    """Names of failed records, order-preserving and de-duplicated.

    A record counts as failed when ``ok`` is falsy (matching the probe
    ``down`` list in ``main``) or it carries a truthy ``error`` field.
    Pure and total: non-dict records, missing/blank/non-str names, and
    ``None`` input are skipped, never raising, so a malformed shard or
    probe record cannot kill the aggregate report.
    """
    names = []
    seen = set()
    for rec in records or []:
        if not isinstance(rec, dict):
            continue
        if rec.get("ok") and not rec.get("error"):
            continue
        name = rec.get("name")
        if not isinstance(name, str) or not name.strip():
            continue
        name = name.strip()
        if name not in seen:
            seen.add(name)
            names.append(name)
    return names


def shard_success_rate(records):
    """Fraction of shard records marked ok, as a float in [0.0, 1.0].

    Pure and total: empty/None input or records without any dict entries
    yield 0.0, and non-dict entries are ignored rather than raising, so a
    malformed shard list cannot kill the aggregate report.
    """
    dicts = [r for r in (records or []) if isinstance(r, dict)]
    if not dicts:
        return 0.0
    return sum(1 for r in dicts if r.get("ok")) / len(dicts)


def median_shard_latency_ms(records):
    """Median latency (ms) over shard records, or None when none are usable.

    Pure and total: non-dict records and missing/non-numeric/negative
    ``ms`` (or ``latency_ms``/``duration_ms``) values are ignored, booleans
    do not count as numbers, and malformed input never raises.
    """
    values = []
    try:
        iterator = iter(records or [])
    except TypeError:
        return None
    for rec in iterator:
        if not isinstance(rec, dict):
            continue
        for key in ("ms", "latency_ms", "duration_ms"):
            value = rec.get(key)
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                continue
            if value < 0 or value != value or value == float("inf"):  # noqa: PLR0124
                continue
            try:
                values.append(float(value))
            except OverflowError:
                continue
            break
    if not values:
        return None
    values.sort()
    mid = len(values) // 2
    if len(values) % 2:
        return values[mid]
    lower, upper = values[mid - 1], values[mid]
    total = lower + upper
    # Keep the usual rounding, but halve first if adding two finite values overflowed.
    return lower / 2 + upper / 2 if total == float("inf") else total / 2


def failure_share_percent(records):
    """Percent of dict shard records that failed, rounded to one decimal.

    Pure and total: non-dict entries are ignored and an empty (or all
    malformed) input yields 0.0 instead of dividing by zero, so a partial
    shard list cannot kill the aggregate report. A record counts as failed
    when its ``ok`` flag is falsy, matching ``failure_cause_counts``.
    """
    try:
        iterator = iter(records)
    except TypeError:
        return 0.0
    total = failed = 0
    for rec in iterator:
        if isinstance(rec, dict):
            total += 1
            if not rec.get("ok"):
                failed += 1
    return round(failed * 100.0 / total, 1) if total else 0.0


if __name__ == "__main__":
    main()


def surface_status_counts(records):
    """Count governed-surface probe rows by status.

    Pure and total: non-dict rows are skipped; ``ok is True`` counts as
    ``ok``, ``ok is False`` as ``down``, and anything else (missing or
    non-bool ``ok``) as ``unknown`` so a malformed probe row is visible
    instead of silently counted as healthy or down. Never raises.
    """
    counts = {"ok": 0, "down": 0, "unknown": 0, "total": 0}
    for rec in records or []:
        if not isinstance(rec, dict):
            continue
        counts["total"] += 1
        if rec.get("ok") is True:
            counts["ok"] += 1
        elif rec.get("ok") is False:
            counts["down"] += 1
        else:
            counts["unknown"] += 1
    return counts


def failure_cause_summary(records):
    """Non-zero failure causes as ``[(cause, count, share), ...]``.

    Pure and total: malformed records are handled by
    ``failure_cause_counts``; returns ``[]`` when there are no failures.
    Sorted by count descending, ties keep the counts order (timeout,
    network, selector, other); each ``share`` is count/total in (0, 1],
    so the report can list every cause without recomputing shares.
    """
    counts = failure_cause_counts(records)
    total = sum(counts.values())
    if not total:
        return []
    ranked = sorted(counts.items(), key=lambda item: -item[1])
    return [(cause, count, count / total) for cause, count in ranked if count]


def shard_outcome_headline(records):
    """One-line aggregate headline data for shard records.

    Pure and total: only a list/tuple of records is read (anything else,
    including ``None``, a dict, a string or a number, yields the empty
    headline); non-dict rows and rows whose ``ok`` is not a bool count
    as ``unknown`` so malformed shards stay visible. ``pass_rate`` is
    ok/total, or 0.0 when there are no records. Never raises.
    """
    headline = {"total": 0, "ok": 0, "failed": 0, "unknown": 0, "pass_rate": 0.0}
    if not isinstance(records, (list, tuple)):
        return headline
    for rec in records:
        headline["total"] += 1
        if isinstance(rec, dict) and rec.get("ok") is True:
            headline["ok"] += 1
        elif isinstance(rec, dict) and rec.get("ok") is False:
            headline["failed"] += 1
        else:
            headline["unknown"] += 1
    if headline["total"]:
        headline["pass_rate"] = headline["ok"] / headline["total"]
    return headline
