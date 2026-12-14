#!/usr/bin/env python3
"""Auto agent · static analysis + multi-model patch drafting (read-only on main).

Half one is deterministic: compile every module, run ruff, run the unit tests and check
the repository's own invariants (a workflow that references a missing CI file, a README
table that does not list a workflow, and so on). Those findings are the work list.

Half two is the AI panel: two different vendors draft a minimal patch for the work list,
a third model judges the anonymous drafts and returns one merged patch, and a deterministic
gate (path allowlist, secret scan, syntax, ruff, unit tests) decides whether the patch may
leave this job at all. Nothing is committed here: out/patch.json is the candidate that the
aggregate job re-validates before it becomes a pull request.

Exit code is 0 unless the job itself breaks; the caller reads out/code-report.json.
"""
import ast
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import patch_guard  # 같은 디렉터리(scripts/). 경로 규칙은 aggregate 와 공유한다.

ROOT = Path(os.environ.get("REPO_ROOT") or Path(__file__).resolve().parents[1]).resolve()
OUT = Path(os.environ.get("OUT_DIR", "out"))
OUT.mkdir(parents=True, exist_ok=True)
TASK = (os.environ.get("TASK") or "").strip()
UI_REPORT = os.environ.get("UI_REPORT") or ""
GH_MODELS = "https://models.github.ai/inference/chat/completions"
POLLINATIONS = "https://text.pollinations.ai/openai"
UA = "hark-auto-agent/1.0 (+github actions)"

# ---------------------------------------------------------------- AI transport


def _post(url, payload, headers, timeout=90):
    data = json.dumps(payload).encode()
    req = urllib.request.Request(url, data=data, method="POST",
                                 headers={"Content-Type": "application/json",
                                          "User-Agent": UA, **headers})
    t0 = time.monotonic()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body = r.read(250000).decode("utf-8", "replace")
            return {"ok": True, "status": r.status,
                    "ms": int((time.monotonic() - t0) * 1000), "body": body}
    except urllib.error.HTTPError as e:
        detail = ""
        try:
            detail = e.read(500).decode("utf-8", "replace")
        except Exception:  # noqa: BLE001
            pass
        return {"ok": False, "status": e.code, "ms": int((time.monotonic() - t0) * 1000),
                "body": "", "error": f"HTTP {e.code} {detail[:200]}"}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "status": 0, "ms": int((time.monotonic() - t0) * 1000),
                "body": "", "error": f"{type(e).__name__}: {str(e)[:160]}"}


def ask(vendor, model, messages, max_tokens=2200, temperature=0.2):
    """One chat completion through a vendor that needs no stored secret."""
    if vendor == "github":
        token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or ""
        if not token:
            return {"ok": False, "error": "no GITHUB_TOKEN"}
        return _post(GH_MODELS, {"model": model, "messages": messages,
                                 "max_tokens": max_tokens, "temperature": temperature},
                     {"Authorization": "Bearer " + token})
    if vendor == "pollinations":
        return _post(POLLINATIONS, {"model": model, "messages": messages,
                                    "max_tokens": max_tokens, "temperature": temperature,
                                    "referrer": "hark-empire-auto-agent"}, {})
    return {"ok": False, "error": f"unknown vendor {vendor}"}


def text_of(res):
    if not res.get("ok"):
        return ""
    try:
        return json.loads(res["body"])["choices"][0]["message"]["content"] or ""
    except Exception:  # noqa: BLE001
        return ""


def github_catalog(token):
    """Model ids this token may call, or [] when the catalog is not reachable."""
    if not token:
        return []
    req = urllib.request.Request("https://models.github.ai/catalog/models",
                                 headers={"Authorization": "Bearer " + token,
                                          "Accept": "application/json", "User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=25) as r:
            data = json.loads(r.read(400000).decode("utf-8", "replace"))
    except Exception:  # noqa: BLE001 - discovery is best effort
        return []
    rows = data if isinstance(data, list) else (data.get("models") or data.get("data") or [])
    ids = []
    for row in rows:
        if isinstance(row, dict):
            mid = row.get("id") or row.get("name")
            if isinstance(mid, str) and "/" in mid:
                ids.append(mid)
        elif isinstance(row, str) and "/" in row:
            ids.append(row)
    return ids


def pick_panel(catalog):
    """One model per publisher, preferring the families that write code well."""
    order = ["openai", "meta", "mistral", "mistralai", "cohere", "microsoft", "deepseek"]
    picked = []
    for want in order:
        hit = next((m for m in catalog if m.split("/")[0].lower().startswith(want)
                    and "embed" not in m.lower()), None)
        if hit:
            picked.append(hit)
    return picked


def json_of(text):
    """Pull the first JSON object out of a model answer (fences, prose, retries)."""
    if not text:
        return None
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.S)
    candidate = fence.group(1) if fence else text
    for chunk in (candidate, candidate[candidate.find("{"):candidate.rfind("}") + 1]):
        try:
            obj = json.loads(chunk)
            return obj if isinstance(obj, dict) else None
        except Exception:  # noqa: BLE001
            continue
    return None


# ---------------------------------------------------------------- static half


def run(cmd, cwd=ROOT, timeout=600):
    t0 = time.monotonic()
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(
        ["scripts", os.environ.get("PYTHONPATH", "")]).strip(os.pathsep)}
    try:
        p = subprocess.run(cmd, shell=isinstance(cmd, str), cwd=cwd, capture_output=True,
                           text=True, timeout=timeout, env=env)
        return {"cmd": cmd if isinstance(cmd, str) else " ".join(cmd), "rc": p.returncode,
                "out": (p.stdout + p.stderr)[-6000:], "ms": int((time.monotonic() - t0) * 1000)}
    except subprocess.TimeoutExpired:
        return {"cmd": str(cmd), "rc": 124, "out": f"timeout after {timeout}s",
                "ms": int((time.monotonic() - t0) * 1000)}
    except Exception as e:  # noqa: BLE001
        return {"cmd": str(cmd), "rc": 127, "out": f"{type(e).__name__}: {e}",
                "ms": int((time.monotonic() - t0) * 1000)}


def syntax_check(*dirs):
    """Parse every module without writing .pyc files into the checkout."""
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
    """ruff CLI, whether it arrives as a binary or only as a module."""
    exe = shutil.which("ruff")
    if exe:
        return [exe]
    try:
        import ruff  # noqa: F401
    except Exception:  # noqa: BLE001
        return []
    return [sys.executable, "-m", "ruff"]


def static_analysis():
    checks, findings = [], []

    comp = syntax_check("scripts", "tests")
    checks.append({"name": "syntax", **comp})
    if comp["rc"] != 0:
        findings.append("syntax check failed: " + comp["out"][-1500:])

    # The repository has older style debt, so only the fatal lint set (syntax and
    # undefined names) is a real finding; the full style count is reported as context.
    ruff = ruff_cmd()
    lint = run([*ruff, "check", ".", "--output-format", "concise", *RUFF_FATAL]) if ruff else \
        {"cmd": "ruff", "rc": 127, "out": "ruff not installed", "ms": 0}
    checks.append({"name": "ruff_fatal", **lint})
    if lint["rc"] != 0:
        findings.append("ruff fatal findings (syntax/undefined names): " + lint["out"][:2500])
    style = run([*ruff, "check", ".", "--output-format", "concise"]) if ruff else \
        {"rc": 0, "out": ""}
    style_count = len([line for line in style["out"].splitlines() if ": " in line])

    units = run([sys.executable, "-m", "pytest", "-q", "tests/test_model_rate_limit.py",
                 "-p", "no:cacheprovider"])
    checks.append({"name": "unit_tests", **units})
    if units["rc"] != 0:
        findings.append("unit tests failed: " + units["out"][-2500:])

    # repository invariants: workflows must only reference files that exist, and every
    # workflow must be listed in the README table
    wf_dir = ROOT / ".github/workflows"
    workflows = sorted(p.name for p in wf_dir.glob("*.yml")) if wf_dir.is_dir() else []
    readme = (ROOT / "README.md").read_text() if (ROOT / "README.md").exists() else ""
    missing_in_readme = [w for w in workflows if w not in readme]
    checks.append({"name": "readme_workflow_table", "rc": 0 if not missing_in_readme else 1,
                   "out": f"workflows={workflows} missing_in_readme={missing_in_readme}", "ms": 0})
    if missing_in_readme:
        findings.append("README.md does not list these workflows: "
                        + ", ".join(missing_in_readme))

    dangling = []
    for wf in wf_dir.glob("*.yml") if wf_dir.is_dir() else []:
        body = wf.read_text()
        for ref in set(re.findall(r"(\.github/ci/[A-Za-z0-9_./-]+)", body)):
            if not (ROOT / ref).exists():
                dangling.append(f"{wf.name} -> {ref}")
    checks.append({"name": "referenced_ci_files", "rc": 0 if not dangling else 1,
                   "out": "; ".join(dangling) or "all referenced CI files exist", "ms": 0})
    if dangling:
        findings.append("workflows reference files that do not exist: " + "; ".join(dangling))

    todos = []
    marker = re.compile(r"\b(" + "TO" "DO" + "|" + "FIX" "ME" + "|" + "X" "XX" + r")\b")
    for path in list((ROOT / "scripts").glob("*.py")) + list((ROOT / "tests").glob("*.py")):
        for i, line in enumerate(path.read_text(errors="replace").splitlines(), 1):
            if marker.search(line):
                todos.append(f"{path.relative_to(ROOT)}:{i}: {line.strip()[:120]}")
    checks.append({"name": "todos", "rc": 0, "out": f"{len(todos)} markers", "ms": 0})

    return {"checks": checks, "findings": findings, "todos": todos[:20],
            "style_warnings": style_count, "workflows": workflows}


# ---------------------------------------------------------------- patch gate

ALLOWED_PREFIX = ("scripts/", "tests/", ".github/ci/", "docs/")
ALLOWED_FILES = ("README.md",)
RUFF_FATAL = ("--select", "E9,F63,F7,F82")
SECRET_PATTERNS = [
    r"ghp_[A-Za-z0-9]{20,}", r"github_pat_[A-Za-z0-9_]{20,}", r"\bsk-[A-Za-z0-9]{20,}",
    r"\bAKIA[0-9A-Z]{16}\b", r"-----BEGIN [A-Z ]*PRIVATE KEY-----", r"x-mcp-token",
    r"EXT_MCP_TOKEN\s*[:=]", r"(?i)\b(password|passwd|secret|api[_-]?key)\s*[:=]\s*[\"'][^\"']{8,}",
]


def gate_patch(candidate):
    """Deterministic acceptance gate for an AI-proposed patch."""
    problems, files = [], []
    raw = candidate.get("files") if isinstance(candidate, dict) else None
    if not isinstance(raw, list) or not raw:
        return {"ok": False, "problems": ["model returned no files"], "files": []}
    total = 0
    for item in raw[:10]:
        if not isinstance(item, dict):
            problems.append("file entry is not an object")
            continue
        path = patch_guard.normalize_repo_path(item.get("path"))
        content = item.get("content")
        if path is None:
            problems.append(f"{str(item.get('path'))[:60]!r}: unusable path")
            continue
        if not isinstance(content, str) or not content.strip():
            problems.append(f"{path}: empty content")
            continue
        if path.startswith(".github/workflows/") or path.startswith(".git/"):
            problems.append(f"{path}: workflow/control files are off limits for the agent")
            continue
        if not (path in ALLOWED_FILES or path.startswith(ALLOWED_PREFIX)):
            problems.append(f"{path}: outside the writable area")
            continue
        if len(content.encode()) > 80000:
            problems.append(f"{path}: {len(content.encode())} bytes, over the 80KB limit")
            continue
        total += len(content.encode())
        if total > 200000:
            problems.append(f"patch is {total} bytes, over the 200KB cap")
            break
        hit = [p for p in SECRET_PATTERNS if re.search(p, content)]
        if hit:
            problems.append(f"{path}: looks like it contains a secret ({hit[0][:24]})")
            continue
        files.append({"path": path, "content": content})
    if not files:
        problems.append("no file survived the path/content gate")
    return {"ok": not problems, "problems": problems, "files": files}


def apply_and_verify(files):
    """Write the candidate into the checkout, verify it, then restore the worktree."""
    written, results, ok = [], [], True
    for f in files:
        target = ROOT / f["path"]
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(f["content"])
        written.append(f["path"])
    syntax = syntax_check("scripts", "tests")
    results.append({"name": "syntax", **syntax})
    ruff = ruff_cmd()
    if ruff:
        lint = run([*ruff, "check", *written, "--output-format", "concise", *RUFF_FATAL])
        results.append({"name": "ruff_fatal_changed", **lint})
        ok = ok and lint["rc"] == 0
    suite = [sys.executable, "-m", "pytest", "-q", "tests", "-p", "no:cacheprovider"]
    units = run(suite)
    if units["rc"] == 4:  # no tests collected → fall back to the known file
        units = run([sys.executable, "-m", "pytest", "-q", "tests/test_model_rate_limit.py",
                     "-p", "no:cacheprovider"])
    results.append({"name": "unit_tests", **units})
    ok = ok and syntax["rc"] == 0 and units["rc"] == 0
    changed_tests = [p for p in written
                     if p.startswith("tests/") and p.endswith(".py") and "conftest" not in p]
    if changed_tests:
        t_run = run([sys.executable, "-m", "pytest", "-q", *changed_tests,
                     "-p", "no:cacheprovider"])
        results.append({"name": "patch_tests", **t_run})
        ok = ok and t_run["rc"] == 0
    # restore every path the candidate touched (the aggregate job re-applies it)
    for path in written:
        subprocess.run(["git", "checkout", "--", path], cwd=ROOT, capture_output=True)
        tracked = subprocess.run(["git", "ls-files", "--error-unmatch", path], cwd=ROOT,
                                 capture_output=True)
        if tracked.returncode != 0:
            (ROOT / path).unlink(missing_ok=True)
    return {"ok": ok, "files": written, "results": results}


# ---------------------------------------------------------------- prompt

SYSTEM = (
    "You are a senior Python maintainer for a small repository of GitHub Actions helper "
    "scripts. You return ONLY a JSON object, no prose. The repository targets Python 3.12, "
    "uses urllib (no requests) in new scripts, keeps every script importable without "
    "network access at import time, and must never contain credentials. Patch rules: "
    "change as few files as possible, keep existing public behaviour and output formats, "
    "never touch .github/workflows/, never invent functions or modules that are not in the "
    "files I show you, and prefer adding a focused unit test over rewriting working code."
)

SCHEMA = """Return exactly:
{"summary": "<one sentence>", "files": [{"path": "<repo relative path>", "content": "<complete new file content>"}], "risks": "<what could break>", "confidence": 0.0}
Writable paths: scripts/*, tests/*, .github/ci/*, docs/*, README.md."""


def repo_map() -> dict:
    """Repo map: every module, its symbols with line ranges, imports and cross-references.

    The map is what lets a multi-file patch stay anchored: the model sees which module owns
    a symbol and what each file imports, instead of inventing helpers that do not exist.
    Written to out/repo-map.json so the aggregate job (and jake-agent) can inspect it.
    """
    modules, symbols = {}, {}
    files = sorted((ROOT / "scripts").glob("*.py")) + sorted((ROOT / "tests").glob("*.py"))
    for path in files:
        rel = str(path.relative_to(ROOT))
        src = path.read_text(errors="replace")
        try:
            tree = ast.parse(src)
        except SyntaxError as e:
            modules[rel] = {"error": f"SyntaxError line {e.lineno}", "bytes": len(src)}
            continue
        imports, entries = [], []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imports += [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                imports.append(node.module)
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                entry = {"name": node.name, "kind": type(node).__name__.replace("Def", ""),
                         "lines": [node.lineno, getattr(node, "end_lineno", node.lineno)]}
                doc = ast.get_docstring(node) or ""
                if doc:
                    entry["doc"] = doc.splitlines()[0][:110]
                if isinstance(node, ast.ClassDef):
                    entry["methods"] = [n.name for n in node.body
                                        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))][:12]
                else:
                    called = sorted({n.func.id for n in ast.walk(node)
                                     if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)})
                    if called:
                        entry["calls"] = called[:12]
                entries.append(entry)
                symbols.setdefault(node.name, []).append(rel)
            elif isinstance(node, ast.Assign):
                for tgt in node.targets:
                    if isinstance(tgt, ast.Name) and tgt.id.isupper():
                        entries.append({"name": tgt.id, "kind": "const", "line": node.lineno})
        modules[rel] = {"bytes": len(src), "lines": src.count("\n") + 1,
                        "imports": sorted(set(imports))[:14], "symbols": entries[:40]}
    rm = {"generated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
          "modules": modules,
          "symbol_index": {k: v for k, v in sorted(symbols.items()) if len(v) > 1}}
    try:
        (OUT / "repo-map.json").write_text(json.dumps(rm, ensure_ascii=False, indent=1))
    except Exception:  # noqa: BLE001
        pass
    return rm


def inventory() -> str:
    """Compact repo map for the prompt: file, lines, symbols with ranges, imports."""
    rm = repo_map()
    rows = []
    for rel, m in rm["modules"].items():
        if m.get("error"):
            rows.append(f"- {rel}: {m['error']}")
            continue
        syms = []
        for s in m.get("symbols") or []:
            if s.get("kind") == "const":
                syms.append(f"{s['name']}@{s['line']}")
            else:
                rng = f"{s['lines'][0]}-{s['lines'][1]}"
                syms.append(f"{s['name']}({rng})" + (f"[cls:{','.join(s['methods'])}]" if s.get("methods") else ""))
        rows.append(f"- {rel} ({m['lines']}L): " + ", ".join(syms[:12]))
        if m.get("imports"):
            rows.append(f"    imports: {', '.join(m['imports'][:8])}")
    if rm.get("symbol_index"):
        rows.append("- shared symbols (reuse, do not redefine): " + ", ".join(
            f"{k}→{'/'.join(v)}" for k, v in list(rm["symbol_index"].items())[:12]))
    return "\n".join(rows)


def context() -> str:
    """Repository snapshot for the panel. Files named in the task come first and whole,
    then a symbol inventory of everything, then truncated bodies while the budget lasts."""
    budget = int(os.environ.get("AI_CONTEXT_BUDGET") or 11000)
    wanted = re.findall(r"[A-Za-z0-9_./-]+\.py", TASK or "")
    wanted = [w.lstrip("./") for w in wanted]
    all_files = ["README.md"] + sorted(str(p.relative_to(ROOT)) for p in
                                       (ROOT / "scripts").glob("*.py")) + sorted(
        str(p.relative_to(ROOT)) for p in (ROOT / "tests").glob("*.py"))
    order = [f for f in order_files(wanted, all_files)]
    parts = []
    for rel in order:
        path = ROOT / rel
        if not path.is_file():
            continue
        body = path.read_text(errors="replace")
        if not any(rel.endswith(w) for w in wanted):
            if len(body) > budget:
                body = body[:budget] + "\n… truncated …"
        parts.append(f"--- FILE {rel} ({len(body)} bytes) ---\n{body}")
        budget -= len(body)
        if budget <= 0:
            break
    return "\n\n".join(parts) + "\n\n### symbol inventory\n" + inventory()


def order_files(wanted, all_files):
    """Task-mentioned files first, in the order they were mentioned, then the rest."""
    picked = []
    for name in wanted:
        for rel in all_files:
            if (rel.endswith("/" + name) or rel == name) and rel not in picked:
                picked.append(rel)
    return picked + [rel for rel in all_files if rel not in picked]


def work_list(static, ui):
    items = list(static["findings"])
    if static["todos"]:
        items += ["existing markers: " + t for t in static["todos"][:5]]
    if ui:
        items += [f"live UI: {i}" for i in ui.get("issues", [])[:6]]
    if TASK:
        items.insert(0, f"owner request: {TASK}")
    return items


def main():
    t_start = time.monotonic()
    started = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    static = static_analysis()
    ui = {}
    if UI_REPORT and Path(UI_REPORT).is_file():
        try:
            ui = json.loads(Path(UI_REPORT).read_text())
        except Exception as e:  # noqa: BLE001
            print(f"[warn] ui report unreadable: {e}")
    todo = work_list(static, ui)
    print(f"[static] {len(static['findings'])} findings, {len(todo)} work items")

    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or ""
    catalog = github_catalog(token)
    live = [(("github", m, m.split("/")[0].title()) for m in pick_panel(catalog))] if catalog \
        else []
    use_github = bool(catalog) or os.environ.get("AI_TRY_GITHUB") == "1"
    panel = [*live]
    if use_github:
        panel += [("github", "openai/gpt-4.1-mini", "Openai"),
                  ("github", "meta/Llama-3.3-70B-Instruct", "Meta"),
                  ("github", "mistral-ai/mistral-small-2503", "Mistral"),
                  ("github", "openai/gpt-4o-mini", "Openai")]
    panel.append(("pollinations", "openai", "Pollinations"))
    judges = [*live[1:]]
    if use_github:
        judges += [("github", "openai/gpt-4o-mini", "Openai"),
                   ("github", "cohere/Cohere-command-a", "Cohere"),
                   ("github", "microsoft/Phi-4", "Microsoft")]
    judges.append(("pollinations", "openai", "Pollinations"))
    rpt_catalog = {"discovered": len(catalog), "sample": catalog[:8],
                   "github_models_used": use_github}
    drafts, calls = [], []
    if todo:
        question = ("Repository snapshot:\n\n" + context() + "\n\nWork list:\n"
                    + "\n".join(f"- {i}" for i in todo[:14])
                    + "\n\nProduce the minimal, safe patch that resolves the work list. "
                    + SCHEMA)
        for vendor, model, family in panel:
            if len(drafts) >= 2:
                break
            if any(family == d["family"] for d in drafts):
                continue  # keep the panel on distinct model families
            res = ask(vendor, model, [{"role": "system", "content": SYSTEM},
                                     {"role": "user", "content": question}])
            obj = json_of(text_of(res))
            calls.append({"vendor": vendor, "model": model, "family": family,
                          "phase": "draft", "ok": res.get("ok", False),
                          "status": res.get("status"), "ms": res.get("ms"),
                          "error": res.get("error", ""), "parsed": bool(obj),
                          "body_head": (res.get("body") or "")[:240].replace("\n", " ")})
            if obj:
                drafts.append({"vendor": vendor, "model": model, "family": family,
                               "patch": obj})
        final = None
        if drafts:
            if len(drafts) == 1:
                final = drafts[0]
            else:
                anonymous = "\n\n".join(
                    f"### CANDIDATE {chr(65 + i)}\n"
                    + json.dumps(d["patch"], ensure_ascii=False)[:12000]
                    for i, d in enumerate(drafts))
                judge_prompt = (
                    "Repository snapshot:\n\n" + context()[:16000]
                    + "\n\nWork list:\n" + "\n".join(f"- {i}" for i in todo[:14])
                    + "\n\nThe two candidates below were written independently, by different "
                      "model families. Judge them: reject any file content that calls a "
                      "function or imports a module the repository does not have, that changes "
                      "working behaviour without need, or that leaves the work list unresolved. "
                      "Return ONE merged patch in the same schema, keeping the strongest parts "
                      "of both.\n\n" + anonymous)
                families = {d["family"] for d in drafts}
                pick = next((j for j in judges if j[2] not in families), judges[0])
                res = ask(pick[0], pick[1], [{"role": "system", "content": SYSTEM},
                                            {"role": "user", "content": judge_prompt}])
                obj = json_of(text_of(res))
                calls.append({"vendor": pick[0], "model": pick[1], "family": pick[2],
                              "phase": "judge", "ok": res.get("ok", False),
                              "status": res.get("status"), "ms": res.get("ms"),
                              "error": res.get("error", ""), "parsed": bool(obj),
                              "body_head": (res.get("body") or "")[:240].replace("\n", " ")})
                final = drafts[0] if not obj else {"vendor": "judge-panel",
                                                   "model": f"{pick[2]}:{pick[1]}",
                                                   "patch": obj}
        else:
            final = None
    else:
        final = None
        print("[ai] nothing on the work list; skipped the panel")

    patch_report = {"candidate": None, "gate": None, "verification": None, "attempts": []}
    if final:
        for attempt in range(3):  # one draft, then up to two repair rounds
            cand = final["patch"]
            gate = gate_patch(cand)
            entry = {"attempt": attempt + 1, "vendor": final["vendor"], "model": final["model"],
                     "summary": str(cand.get("summary", ""))[:200],
                     "paths": [f["path"] for f in gate["files"]],
                     "gate": gate["problems"], "verified": None}
            if not gate["ok"]:
                patch_report["attempts"].append(entry)
                if attempt >= 2:
                    break
                print("[gate] rejected before running; repair round")
                repair = (question + "\n\nYour previous patch was rejected by the deterministic "
                          "gate before it could run:\n" + "\n".join(gate["problems"])
                          + "\nFix only those points (paths, size, secrets, empty files) and "
                          "return the corrected complete patch in the same JSON schema.")
                res = ask(final["vendor"], final["model"],
                          [{"role": "system", "content": SYSTEM},
                           {"role": "user", "content": repair}])
                obj = json_of(text_of(res))
                calls.append({"vendor": final["vendor"], "model": final["model"],
                              "family": "repair-gate", "phase": "repair",
                              "ok": res.get("ok", False), "status": res.get("status"),
                              "ms": res.get("ms"), "error": res.get("error", ""),
                              "parsed": bool(obj)})
                if not obj:
                    break
                final = {"vendor": final["vendor"], "model": final["model"], "patch": obj}
                continue
            ver = apply_and_verify(gate["files"])
            entry["verified"] = ver["ok"]
            entry["checks"] = [{"name": r["name"], "rc": r["rc"], "out": r["out"][-900:]}
                               for r in ver["results"]]
            patch_report["attempts"].append(entry)
            patch_report["candidate"] = {
                "vendor": final["vendor"], "model": final["model"],
                "summary": cand.get("summary", ""),
                "paths": [f["path"] for f in gate["files"]],
                "risks": str(cand.get("risks", ""))[:600]}
            patch_report["gate"] = gate["problems"]
            patch_report["verification"] = {"ok": ver["ok"], "files": ver["files"],
                                            "results": [{"name": r["name"], "rc": r["rc"],
                                                         "out": r["out"][:1200]}
                                                        for r in ver["results"]]}
            if ver["ok"]:
                (OUT / "patch.json").write_text(json.dumps(
                    {"summary": cand.get("summary", ""),
                     "risks": str(cand.get("risks", ""))[:600],
                     "model": f"{final['vendor']}:{final['model']}",
                     "files": gate["files"]}, ensure_ascii=False, indent=1))
                print(f"[gate] patch accepted: {ver['files']}")
                break
            print(f"[gate] patch rejected by checks (attempt {attempt + 1}/3); repair round")
            failure = "\n\n".join(f"{r['name']} (rc={r['rc']}):\n{r['out'][-1200:]}"
                                   for r in ver["results"] if r["rc"] != 0)
            repair = (question + "\n\nYour previous patch failed these checks. Read the "
                      "error text below carefully, match the repository's real behaviour, "
                      "and return the corrected complete patch in the same JSON schema.\n\n"
                      + failure[:6000])
            res = ask(final["vendor"], final["model"],
                      [{"role": "system", "content": SYSTEM},
                       {"role": "user", "content": repair}])
            obj = json_of(text_of(res))
            calls.append({"vendor": final["vendor"], "model": final["model"],
                          "family": "repair", "phase": "repair",
                          "ok": res.get("ok", False), "status": res.get("status"),
                          "ms": res.get("ms"), "error": res.get("error", ""),
                          "parsed": bool(obj),
                          "body_head": (res.get("body") or "")[:240].replace("\n", " ")})
            if not obj:
                break
            final = {"vendor": final["vendor"], "model": final["model"], "patch": obj}

    report = {
        "kind": "code-agent",
        "started": started,
        "finished": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "seconds": round(time.monotonic() - t_start, 1),
        "task": TASK,
        "static": static,
        "work_list": todo,
        "ui_issues": (ui.get("issues") or [])[:10],
        "panel_calls": calls,
        "catalog": rpt_catalog,
        "patch": patch_report,
        "patch_ready": bool(patch_report["verification"]
                            and patch_report["verification"]["ok"]),
    }
    (OUT / "code-report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1,
                                                     default=str))
    lines = ["### 자동 코딩 에이전트", "",
             f"- 정적 검사: {len(static['findings'])}건 문제 / 실행 {len(static['checks'])}종",
             f"- 작업 목록: {len(todo)}건", ]
    for c in calls:
        lines.append(f"- AI {c['phase']}: {c['vendor']}:{c['model']} — "
                     f"{'ok' if c['ok'] else 'fail'} {c['ms']}ms"
                     + (f" ({c['error'][:80]})" if c.get("error") else ""))
    if patch_report["candidate"]:
        lines.append(f"- 패치 후보: {patch_report['candidate']['summary'][:160]} "
                     f"({', '.join(patch_report['candidate']['paths']) or 'none'})")
    lines.append(f"- 패치 준비: {'검증 통과' if report['patch_ready'] else '없음/미통과'}")
    md = "\n".join(lines) + "\n"
    (OUT / "code-result.md").write_text(md)
    step = os.environ.get("GITHUB_STEP_SUMMARY")
    if step:
        with open(step, "a") as f:
            f.write(md)
    print(md)


if __name__ == "__main__":
    main()
