"""UI부: for each target. Repo (github URL / .git, optional #branch) -> clone, install, lint, build, serve, screenshot + Lighthouse.
Live URL -> screenshot + Lighthouse only. Page paths: task lines starting with '/' (default '/')."""
import hashlib
import json
import os
import pathlib
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

from common import OUT, TARGETS, TASK, clone_url, finish, forget_clone_token, run_command, stop_group, untrusted_env
from playwright.sync_api import sync_playwright

PATHS = [l.strip() for l in TASK.splitlines() if l.strip().startswith("/")] or ["/"]
LOGS = OUT / "logs"; LOGS.mkdir(exist_ok=True); SHOTS = OUT / "shots"; SHOTS.mkdir(exist_ok=True); LH = OUT / "lighthouse"; LH.mkdir(exist_ok=True)
LIGHTHOUSE = pathlib.Path(__file__).resolve().parents[1] / ".github/ci/ui/node_modules/.bin/lighthouse"

def sh(cmd, cwd=None, log=None, timeout=900, env=None, untrusted=False):
    t0 = time.monotonic()
    rc, out = run_command(cmd, cwd=cwd, timeout=timeout, env=env, untrusted=untrusted)
    if log: (LOGS / log).write_text(out[-200000:])
    return rc, round(time.monotonic() - t0, 2), out
def serve(cmd, cwd=None):
    """Start a preview server in its own process group so stop_group() also ends the real server, not just the shell.
    It runs the target repository's code, so it gets no credentials."""
    return subprocess.Popen(cmd, shell=True, cwd=cwd, start_new_session=True, env=untrusted_env())
def package_scripts(pkg):
    """package.json scripts as a dict; a broken or oddly shaped file means "no scripts", not a crashed run."""
    try: scripts = json.loads(pathlib.Path(pkg).read_text()).get("scripts")
    except (OSError, ValueError, AttributeError): return {}
    return scripts if isinstance(scripts, dict) else {}
def clone_dir(target):
    """Per-target clone name: same-named repos, or two branches of one repo, must not share a directory."""
    repo = target.partition("#")[0]
    return slug(repo.rstrip("/").split("/")[-1].replace(".git", "")) + "-" + hashlib.sha1(target.encode("utf-8")).hexdigest()[:8]
def safe_shoot(base, tag):
    """shoot(), but a missing browser or a broken page costs this target only, not the whole report."""
    try: return shoot(base, tag), ""
    except Exception as e:  # noqa: BLE001 - Playwright raises its own error types
        return [], f"{type(e).__name__}: {e}"[:300]
def slug(s): return re.sub(r"[^a-zA-Z0-9]+", "_", s)[:60]
def wait_up(url, secs=90):
    for _ in range(secs):
        try: urllib.request.urlopen(url, timeout=3).close(); return True
        except urllib.error.HTTPError: return True  # 404/401 도 "서버는 떴다" — 예전에는 90초를 다 쓰고 포기했다
        except (OSError, ValueError): time.sleep(1)
    return False
def shoot(base, tag):
    res = []
    with sync_playwright() as playwright:
        chromium = playwright.chromium.executable_path
    for p in PATHS:
        u = base.rstrip("/") + p; s = slug(tag + p)
        rc, shot_seconds, _ = sh([sys.executable, str(pathlib.Path(__file__).with_name("shot.py")), u, str(SHOTS / s)], timeout=120)
        lrc, lighthouse_seconds, _ = sh([
            str(LIGHTHOUSE), u, "--quiet", "--chrome-flags=--headless=new --no-sandbox",
            "--output=json", "--output=html", f"--output-path={LH}/{s}",
            "--only-categories=performance,accessibility,best-practices,seo",
        ], timeout=300, env={"CHROME_PATH": chromium})
        scores = {}
        try:
            j = json.loads(pathlib.Path(f"{LH}/{s}.report.json").read_text())
            scores = {k: round((v.get("score") or 0) * 100) for k, v in j["categories"].items()}
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            scores = {}
        res.append({"url": u, "screenshot_rc": rc, "lighthouse": scores, "lighthouse_rc": lrc,
                    "screenshot_seconds": shot_seconds, "lighthouse_seconds": lighthouse_seconds})
    return res
def page_summary(page):
    return (f"- {page['url']}: Lighthouse {page['lighthouse'] or 'failed'} "
            f"({page['lighthouse_seconds']}s); screenshots {page['screenshot_seconds']}s")

md, data = [], []
for t in TARGETS:
    is_repo = bool(re.match(r"https?://(www\.)?github\.com/[^/]+/[^/#]+", t) or t.endswith(".git"))
    if not is_repo:
        r, err = safe_shoot(t, slug(t)); data.append({"target": t, "pages": r, **({"error": err} if err else {})})
        md += [f"## {t} (live URL)"] + [page_summary(x) for x in r] + ([f"- ERROR: {err}"] if err else []) + [""]; continue
    repo, _, branch = t.partition("#"); name = clone_dir(t); steps = {}; err = ""
    d = tempfile.mkdtemp(prefix=f"{name}-")  # fresh per run: a fixed /tmp/<name> broke a repeated target and was never removed
    tok = os.environ.get("EMPIRE_PAT", "")
    url = clone_url(repo, tok)
    rc, s, _ = sh(f"git clone --depth 1 {'-b ' + shlex.quote(branch) if branch else ''} {shlex.quote(url)} {shlex.quote(d)}", log=f"{name}_clone.log", timeout=300); steps["clone"] = (rc, s)
    if rc == 0 and url != repo and not forget_clone_token(sh, d, repo, log=f"{name}_remote.log"):
        rc, err = 1, "could not remove the token from the clone's remote URL"; steps["remote"] = (1, 0)
    if rc == 0:
        pkg = pathlib.Path(d, "package.json")
        if pkg.exists():
            scripts = package_scripts(pkg)
            pm = "pnpm" if pathlib.Path(d, "pnpm-lock.yaml").exists() else "yarn" if pathlib.Path(d, "yarn.lock").exists() else "npm"
            inst = {"pnpm": "corepack enable && pnpm install --frozen-lockfile || pnpm install", "yarn": "corepack enable && yarn install", "npm": "npm ci || npm install"}[pm]
            steps["install"] = sh(inst, d, f"{name}_install.log", untrusted=True)[:2]
            if "lint" in scripts: steps["lint"] = sh(f"{pm} run lint", d, f"{name}_lint.log", untrusted=True)[:2]
            if "build" in scripts: steps["build"] = sh(f"{pm} run build", d, f"{name}_build.log", untrusted=True)[:2]
            static = next((x for x in ["dist", "build", "out", "public"] if pathlib.Path(d, x, "index.html").exists()), None)
            if static: srv = serve(f"{shlex.quote(sys.executable)} -m http.server 4173 -d {d}/{static}"); base = "http://127.0.0.1:4173"
            elif "start" in scripts or "preview" in scripts:
                srv = serve(f"PORT=4173 {pm} run {'preview' if 'preview' in scripts else 'start'} -- --port 4173", d); base = "http://127.0.0.1:4173"
            else: srv, base = None, None
        else:
            if pathlib.Path(d, "requirements.txt").exists(): steps["install"] = sh("pip install -r requirements.txt", d, f"{name}_install.log", untrusted=True)[:2]
            steps["lint"] = sh("ruff check .", d, f"{name}_lint.log", untrusted=True)[:2]
            srv = serve(f"{shlex.quote(sys.executable)} -m http.server 4173 -d {d}") if pathlib.Path(d, "index.html").exists() else None
            base = "http://127.0.0.1:4173" if srv else None
        try: pages, err = safe_shoot(base, name) if base and wait_up(base) else ([], "")
        finally: stop_group(srv)  # 포트 4173 을 다음 타깃이 쓸 수 있게 서버 그룹째 정리
    else: pages = []
    shutil.rmtree(d, ignore_errors=True)  # node_modules and builds add up to gigabytes per target
    data.append({"target": t, "steps": steps, "pages": pages, **({"error": err} if err else {})})
    md += [f"## {t}"] + [f"- {k}: {'OK' if v[0] == 0 else 'FAIL rc=' + str(v[0])} ({v[1]}s)" for k, v in steps.items()]
    md += [page_summary(x) for x in pages] or [f"- ERROR: {err}" if err else "- no servable output found for screenshots"]
    md.append("")
if not TARGETS: md.append("No targets given. Pass repo URLs (optionally #branch) or live URLs in `targets`.")
md.append("Artifacts: `shots/`, `lighthouse/` (HTML+JSON), `logs/`.")
finish("ui", "UI부 Build/Lint/Screens", md, data)
