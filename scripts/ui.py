"""UI부: for each target. Repo (github URL / .git, optional #branch) -> clone, install, lint, build, serve, screenshot + Lighthouse.
Live URL -> screenshot + Lighthouse only. Page paths: task lines starting with '/' (default '/')."""
import json
import os
import pathlib
import re
import subprocess
import time
import urllib.request

from common import OUT, TARGETS, TASK, finish
from playwright.sync_api import sync_playwright

PATHS = [l.strip() for l in TASK.splitlines() if l.strip().startswith("/")] or ["/"]
LOGS = OUT / "logs"; LOGS.mkdir(exist_ok=True); SHOTS = OUT / "shots"; SHOTS.mkdir(exist_ok=True); LH = OUT / "lighthouse"; LH.mkdir(exist_ok=True)
LIGHTHOUSE = pathlib.Path(__file__).resolve().parents[1] / ".github/ci/ui/node_modules/.bin/lighthouse"

def sh(cmd, cwd=None, log=None, timeout=900, env=None):
    t0 = time.monotonic()
    try: p = subprocess.run(cmd, shell=isinstance(cmd, str), cwd=cwd, check=False, capture_output=True, text=True, timeout=timeout, env={**os.environ, **(env or {})}); rc, out = p.returncode, p.stdout + p.stderr
    except subprocess.TimeoutExpired: rc, out = 124, f"timeout after {timeout}s"
    except OSError as e: rc, out = 127, str(e)
    if log: (LOGS / log).write_text(out[-200000:])
    return rc, round(time.monotonic() - t0, 2), out
def slug(s): return re.sub(r"[^a-zA-Z0-9]+", "_", s)[:60]
def wait_up(url, secs=90):
    for _ in range(secs):
        try: urllib.request.urlopen(url, timeout=3); return True
        except (OSError, ValueError): time.sleep(1)
    return False
def shoot(base, tag):
    res = []
    with sync_playwright() as playwright:
        chromium = playwright.chromium.executable_path
    for p in PATHS:
        u = base.rstrip("/") + p; s = slug(tag + p)
        rc, shot_seconds, _ = sh(["python", "scripts/shot.py", u, str(SHOTS / s)], timeout=120)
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
        r = shoot(t, slug(t)); data.append({"target": t, "pages": r}); md += [f"## {t} (live URL)"] + [page_summary(x) for x in r] + [""]; continue
    repo, _, branch = t.partition("#"); name = slug(repo.split("/")[-1].replace(".git", "")); d = f"/tmp/{name}"; steps = {}
    tok = os.environ.get("EMPIRE_PAT", "")
    url = repo.replace("https://", f"https://x-access-token:{tok}@") if tok and "github.com" in repo else repo
    rc, s, _ = sh(f"git clone --depth 1 {'-b ' + branch if branch else ''} '{url}' {d}", log=f"{name}_clone.log", timeout=300); steps["clone"] = (rc, s)
    if rc == 0:
        pkg = pathlib.Path(d, "package.json")
        if pkg.exists():
            scripts = json.loads(pkg.read_text()).get("scripts", {})
            pm = "pnpm" if pathlib.Path(d, "pnpm-lock.yaml").exists() else "yarn" if pathlib.Path(d, "yarn.lock").exists() else "npm"
            inst = {"pnpm": "corepack enable && pnpm install --frozen-lockfile || pnpm install", "yarn": "corepack enable && yarn install", "npm": "npm ci || npm install"}[pm]
            steps["install"] = sh(inst, d, f"{name}_install.log")[:2]
            if "lint" in scripts: steps["lint"] = sh(f"{pm} run lint", d, f"{name}_lint.log")[:2]
            if "build" in scripts: steps["build"] = sh(f"{pm} run build", d, f"{name}_build.log")[:2]
            static = next((x for x in ["dist", "build", "out", "public"] if pathlib.Path(d, x, "index.html").exists()), None)
            if static: srv = subprocess.Popen(f"python -m http.server 4173 -d {d}/{static}", shell=True); base = "http://127.0.0.1:4173"
            elif "start" in scripts or "preview" in scripts:
                srv = subprocess.Popen(f"PORT=4173 {pm} run {'preview' if 'preview' in scripts else 'start'} -- --port 4173", shell=True, cwd=d); base = "http://127.0.0.1:4173"
            else: srv, base = None, None
        else:
            if pathlib.Path(d, "requirements.txt").exists(): steps["install"] = sh("pip install -r requirements.txt", d, f"{name}_install.log")[:2]
            steps["lint"] = sh("ruff check .", d, f"{name}_lint.log")[:2]
            srv = subprocess.Popen(f"python -m http.server 4173 -d {d}", shell=True) if pathlib.Path(d, "index.html").exists() else None
            base = "http://127.0.0.1:4173" if srv else None
        pages = shoot(base, name) if base and wait_up(base) else []
        if srv: srv.kill()
    else: pages = []
    data.append({"target": t, "steps": steps, "pages": pages})
    md += [f"## {t}"] + [f"- {k}: {'OK' if v[0] == 0 else 'FAIL rc=' + str(v[0])} ({v[1]}s)" for k, v in steps.items()]
    md += [page_summary(x) for x in pages] or ["- no servable output found for screenshots"]
    md.append("")
if not TARGETS: md.append("No targets given. Pass repo URLs (optionally #branch) or live URLs in `targets`.")
md.append("Artifacts: `shots/`, `lighthouse/` (HTML+JSON), `logs/`.")
finish("ui", "UI부 Build/Lint/Screens", md, data)
