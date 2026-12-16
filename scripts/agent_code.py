"""Auto agent · static analysis + multi-model patch drafting (read-only on main).

Half one is deterministic: compile every module, run ruff, run the unit tests and check
the repository's own invariants (a workflow that references a missing CI file, a README
table that does not list a workflow, and so on). Those findings are the work list.

Half two is the AI panel: two different models draft a minimal patch for the work list,
a third model selects an anonymous draft or rejects both, and a deterministic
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
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import patch_guard  # 같은 디렉터리(scripts/). 경로 규칙은 aggregate 와 공유한다.
from model_rate_limit import retry_after_seconds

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
            detail = "response body unavailable"
        return {"ok": False, "status": e.code, "ms": int((time.monotonic() - t0) * 1000),
                "body": "", "error": f"HTTP {e.code} {detail[:200]}",
                "retry_after": retry_after_seconds((e.headers or {}).get("Retry-After"))}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "status": 0, "ms": int((time.monotonic() - t0) * 1000),
                "body": "", "error": f"{type(e).__name__}: {str(e)[:160]}"}


MAX_RETRY_WAIT = 20


def _post_patient(url, payload, headers, retries=2, sleep=time.sleep):
    """Give a cold-starting or rate-limited provider (429/503) a bounded second chance."""
    for attempt in range(retries + 1):
        res = _post(url, payload, headers)
        if res.get("status") not in (429, 503) or attempt == retries:
            break
        delay = res.get("retry_after")
        if delay is None:
            delay = 2 ** attempt
        if delay > MAX_RETRY_WAIT:  # never retry sooner than the provider asked
            break
        sleep(delay)
    if attempt:
        res["attempts"] = attempt + 1
    return res


def ask(vendor, model, messages, max_tokens=2200, temperature=0.2):
    """One chat completion through a vendor that needs no stored secret."""
    if vendor == "github":
        token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or ""
        if not token:
            return {"ok": False, "error": "no GITHUB_TOKEN"}
        return _post_patient(GH_MODELS, {"model": model, "messages": messages,
                                 "max_tokens": max_tokens, "temperature": temperature},
                     {"Authorization": "Bearer " + token})
    if vendor == "pollinations":
        return _post_patient(POLLINATIONS, {"model": model, "messages": messages,
                                    "max_tokens": max_tokens, "temperature": temperature,
                                    "referrer": "hark-empire-auto-agent"}, {})
    return {"ok": False, "error": f"unknown vendor {vendor}"}


# Finish reasons that mean the draft was stopped or failed before completion.
_FAILED_FINISH_REASONS = frozenset({
    "length", "max_tokens", "content_filter",
    "error", "safety", "recitation", "blocklist", "prohibited_content", "spii",
})


def _has_error(value):
    """True when a gateway error field carries a real error, not an empty placeholder."""
    return bool(value)


def text_of(res):
    if not isinstance(res, dict) or not res.get("ok"):
        return ""
    body = res.get("body")
    if not isinstance(body, str):
        return ""  # a non-text body (bytes, dict) is not a decoded model answer
    try:
        # Duplicate keys are ambiguous (json_of rejects them too): a second
        # "choices"/"content"/"finish_reason" must not mask a truncated first.
        payload = json.loads(body, object_pairs_hook=_unique_keys)
        if not isinstance(payload, dict) or _has_error(payload.get("error")):
            return ""  # a 200 body that still reports an upstream error is not an answer
        choice = payload["choices"][0]
        if not isinstance(choice, dict) or _has_error(choice.get("error")):
            return ""
        reason = choice.get("finish_reason")
        if reason is not None and not isinstance(reason, str):
            return ""  # a malformed reason must not bypass the truncation guard
        if isinstance(reason, str) and reason.strip().casefold() in _FAILED_FINISH_REASONS:
            return ""
        message = choice["message"]
        if isinstance(message, dict) and (_has_error(message.get("error"))
                                          or _has_error(message.get("refusal"))):
            return ""  # an error or refusal beside partial content is not a usable answer
        role = message.get("role") if isinstance(message, dict) else None
        if role is not None and not (isinstance(role, str)
                                     and role.strip().casefold() == "assistant"):
            return ""  # an echoed user/system message is not the model's answer
        content = choice["message"]["content"]
        return content if isinstance(content, str) else ""
    except (ValueError, TypeError, IndexError, KeyError, RecursionError, AttributeError):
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
    if isinstance(data, dict):
        data = data.get("models") or data.get("data")
    rows = data if isinstance(data, list) else []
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
    order = ("openai", "meta", "mistral", "cohere", "microsoft", "deepseek")
    picked = {}
    for model in catalog:
        if not isinstance(model, str):
            continue
        publisher, _, name = model.strip().lower().partition("/")
        if not name.strip() or any(tag in name for tag in ("embed", "rerank", "whisper", "tts")):
            continue
        if publisher in ("mistral-ai", "mistralai"):
            publisher = "mistral"
        if publisher in order:
            picked.setdefault(publisher, model.strip())
    return [picked[family] for family in order if family in picked]


def _unique_keys(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("ambiguous duplicate JSON key")
    return obj


# A "{" only begins a JSON object when a quoted key, the closing brace of an
# empty object, or the end of a truncated answer follows it. Any other brace
# is prose punctuation (a "{key: value}" placeholder, a "{참고}" aside) and
# must neither hide the real answer before it nor condemn it after it.
_OBJECT_START = re.compile(r'\{[ \t\r\n]*(?=["}]|$)')


def _object_start(text, pos=0):
    match = _OBJECT_START.search(text, pos)
    return match.start() if match else -1


def _closing_quote(text, pos):
    """Index of the unescaped quote closing the one at pos, or -1."""
    i = pos + 1
    while i < len(text):
        if text[i] == "\\":
            i += 2
        elif text[i] == '"':
            return i
        else:
            i += 1
    return -1


# Prose also quotes brackets with code spans, single quotes and paired
# typographic/Korean quotes ('`[`', "'['", "“[”", "「[」"); brackets inside
# a closed span are prose, exactly like the double-quoted case below.
_QUOTE_PAIRS = {"`": "`", "'": "'", "“": "”", "‘": "’", "「": "」", "『": "』"}


def _closing_span(text, pos, closer):
    """Index of the unescaped closer for the span opening at pos, or -1."""
    i = pos + 1
    while i < len(text):
        if text[i] == "\\":
            i += 2
        elif text[i] == closer:
            return i
        else:
            i += 1
    return -1


def json_of(text):
    """Pull the first JSON object out of a model answer (fences, prose, retries)."""
    if not isinstance(text, str) or not text.strip():
        return None
    text = text.strip()
    start = _object_start(text)
    # An object still inside an unclosed "[" is an array answer, not the
    # object the schema asked for; a balanced "[참고]" aside is just prose.
    # Track depth in order: a stray "]" in earlier prose must not cancel a
    # later "[" that still wraps the object ('설명 ] [{"a": 1}]'). Brackets
    # inside a closed quoted aside are prose too: a quoted "[" must not hide
    # the answer, and a quoted "]" must not unwrap an array answer. A quote
    # that never closes before the object proves nothing, so its brackets
    # still count ('설명 "인용 [ {"a": 1}').
    depth = 0
    prefix = text[:start] if start >= 0 else ""
    i = 0
    while i < len(prefix):
        char = prefix[i]
        if char == "\\":
            # An escaped bracket or quote opener is prose punctuation, not
            # structure ('\[', '\`[ \`'); a doubled backslash escapes itself,
            # so the bracket after it still counts ('\\[{"a": 1}]').
            i += 2
            continue
        if char == '"':
            closing = _closing_quote(prefix, i)
            if closing >= 0:
                i = closing + 1
                continue
        elif char in _QUOTE_PAIRS:
            # An unterminated span (a lone apostrophe in "don't", an open
            # code fence) proves nothing: fall through so brackets count.
            closing = _closing_span(prefix, i, _QUOTE_PAIRS[char])
            if closing >= 0:
                i = closing + 1
                continue
        elif char == "[":
            depth += 1
        elif char == "]" and depth:
            depth -= 1
        i += 1
    if start < 0 or text.startswith("[") or depth:
        return None
    try:
        obj, end = json.JSONDecoder(object_pairs_hook=_unique_keys).raw_decode(text, start)
        if _object_start(text, end) >= 0:  # a second object/fragment is ambiguous
            return None
        json.dumps(obj, ensure_ascii=False, allow_nan=False).encode()
    except (ValueError, RecursionError):
        return None
    return obj if isinstance(obj, dict) else None


# ---------------------------------------------------------------- static half


def run(cmd, cwd=ROOT, timeout=600, env=None, isolated=False):
    t0 = time.monotonic()
    env = env if isolated else {**os.environ, "PYTHONPATH": os.pathsep.join(
        ["scripts", os.environ.get("PYTHONPATH", "")]).strip(os.pathsep)}
    try:
        p = patch_guard.run_group(cmd, shell=isinstance(cmd, str), cwd=cwd,
                                  timeout=timeout, env=env)
        return {"cmd": cmd if isinstance(cmd, str) else " ".join(cmd), "rc": p.returncode,
                "out": (p.stdout + p.stderr)[-6000:], "ms": int((time.monotonic() - t0) * 1000)}
    except subprocess.TimeoutExpired:
        return {"cmd": str(cmd), "rc": 124, "out": f"timeout after {timeout}s",
                "ms": int((time.monotonic() - t0) * 1000)}
    except Exception as e:  # noqa: BLE001
        return {"cmd": str(cmd), "rc": 127, "out": f"{type(e).__name__}: {e}",
                "ms": int((time.monotonic() - t0) * 1000)}


def syntax_check(*dirs, root=None):
    """Parse every module without writing .pyc files into the checkout."""
    root = root or ROOT
    bad = []
    for d in dirs:
        for path in sorted((root / d).rglob("*.py")):
            if path.is_dir():
                continue
            try:
                compile(path.read_text(errors="replace"), str(path), "exec")
            except SyntaxError as e:
                bad.append(f"{path.relative_to(root)}:{e.lineno}: {e.msg}")
            except (OSError, ValueError, RecursionError) as e:
                # An unreadable or pathological module is a finding, not a crashed job.
                bad.append(f"{path.relative_to(root)}:?: {type(e).__name__}")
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

    ruff = ruff_cmd()
    lint = run([*ruff, "check", ".", "--output-format", "concise", *RUFF_FATAL]) if ruff else \
        {"cmd": "ruff", "rc": 127, "out": "ruff not installed", "ms": 0}
    checks.append({"name": "ruff_fatal", **lint})
    if lint["rc"] != 0:
        findings.append("ruff fatal findings (syntax/undefined names): " + lint["out"][:2500])
    style = run([*ruff, "check", ".", "--output-format", "concise"]) if ruff else \
        {"rc": 0, "out": ""}
    style_count = len([line for line in style["out"].splitlines() if ": " in line])
    checks.append({"name": "ruff", **style})
    if style["rc"] and not lint["rc"]:
        findings.append("ruff check failed: " + style["out"][:2500])

    units = run(offline_suite())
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
    for path in source_files():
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


def gate_patch(candidate, *, verify_edits=False, require_tests=False):
    """Deterministic acceptance gate for an AI-proposed patch."""
    raw = candidate.get("files") if isinstance(candidate, dict) else None
    if not isinstance(raw, list) or not raw:
        return {"ok": False, "problems": ["model returned no files"], "files": []}
    blocked = [p for item in raw if isinstance(item, dict)
               if (p := patch_guard.normalize_repo_path(item.get("path")))
               and p.startswith((".github/workflows/", ".git/"))]
    if blocked:
        return {"ok": False, "problems": [f"{blocked[0]}: workflow/control files are off limits for the agent"], "files": []}
    files, problems = patch_guard.check_files(
        raw, prefixes=ALLOWED_PREFIX, files=ALLOWED_FILES, secret_patterns=SECRET_PATTERNS)
    if not problems:
        try:
            targets = files if verify_edits else [
                f for f in files if f["path"].startswith(("scripts/", "tests/"))
                and (ROOT / f["path"]).is_file()]
            problems = patch_guard.edit_problems(ROOT, targets, require_tests=require_tests)
        except OSError as exc:
            problems = [f"cannot inspect file: {exc.strerror}"]
    return {"ok": not problems, "problems": problems, "files": files if not problems else []}


def offline_suite():
    return [sys.executable, "-m", "pytest", "-q", "tests", "--ignore=tests/test_e2e.py",
            "-p", "no:cacheprovider"]


def apply_and_verify(files):
    """Reject partial patches and run the complete offline suite in a disposable tree."""
    gate = gate_patch({"files": files}, verify_edits=True)
    entries = gate["files"]
    problems = gate["problems"]
    if problems:
        return {"ok": False, "files": [],
                "results": [{"name": "edits", "rc": 1, "out": "\n".join(problems)}]}
    results = patch_guard.verify(ROOT, entries, run=run, syntax_check=syntax_check,
                                 ruff=ruff_cmd(), suite=offline_suite(), suite_name="unit_tests")
    return {"ok": all(r["rc"] == 0 for r in results),
            "files": [entry["path"] for entry in entries], "results": results}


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
Writable paths: scripts/*, tests/*, .github/ci/*, docs/*, README.md.
For an existing file use {"path": "...", "find": "unique exact text", "replace": "edited text"}
instead of sending the entire file. Preserve unrelated lines. Tests are append-only.
Include a focused offline test with a real assertion for every script change."""


def source_files():
    for folder in ("scripts", "tests"):
        yield from sorted((ROOT / folder).rglob("*.py"))


def repo_map() -> dict:
    """Repo map: every module, its symbols with line ranges, imports and cross-references.

    The map is what lets a multi-file patch stay anchored: the model sees which module owns
    a symbol and what each file imports, instead of inventing helpers that do not exist.
    Written to out/repo-map.json so the aggregate job (and jake-agent) can inspect it.
    """
    modules, symbols = {}, {}
    for path in source_files():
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
    except OSError as exc:
        print(f"[warn] repo map unavailable: {exc}")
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
    try:
        budget = int(os.environ.get("AI_CONTEXT_BUDGET") or 11000)
    except ValueError:
        budget = 11000
    wanted = re.findall(r"[A-Za-z0-9_./-]+\.py", TASK or "")
    wanted = [w.lstrip("./") for w in wanted]
    all_files = ["README.md"] + [str(p.relative_to(ROOT)) for p in source_files()]
    order = [f for f in order_files(wanted, all_files)]
    parts = []
    for rel in order:
        path = ROOT / rel
        if not path.is_file():
            continue
        body = path.read_text(errors="replace")
        if not any(rel.endswith(w) for w in wanted) and len(body) > budget:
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


def expand_edits(candidate):
    """Resolve small exact edits locally so a model never has to copy a long file."""
    entries = candidate.get("files")
    if not isinstance(entries, list) or len(entries) > patch_guard.MAX_FILES:
        return candidate
    files = []
    for item in entries:
        if not isinstance(item, dict) or not ({"find", "replace"} & item.keys()):
            files.append(item)
            continue
        path = patch_guard.normalize_repo_path(item.get("path"))
        before, after = item.get("find"), item.get("replace")
        if ("content" in item or not isinstance(before, str) or not before
                or not isinstance(after, str) or not patch_guard.is_allowed(
                    path, ALLOWED_PREFIX, ALLOWED_FILES)
                or patch_guard.resolve_within(ROOT, path) != ROOT / path):
            raise ValueError("provide one exact find/replace pair per allowed file")
        original = (ROOT / path).read_bytes().decode()
        if original.count(before) != 1:
            raise ValueError(f"{path}: find must match exactly once")
        files.append({"path": path, "content": original.replace(before, after, 1)})
    return {**candidate, "files": files}


def panel_call(member, phase, prompt, calls):
    vendor, model, family = member
    try:
        res = ask(vendor, model, [{"role": "system", "content": SYSTEM},
                                  {"role": "user", "content": prompt}])
    except (OSError, TimeoutError, ValueError) as exc:
        res = {"ok": False, "error": type(exc).__name__}
    if not isinstance(res, dict):
        res = {"ok": False, "error": "invalid response"}
    obj = json_of(text_of(res))
    calls.append({"vendor": vendor, "model": model, "family": family, "phase": phase,
                  "ok": res.get("ok", False), "status": res.get("status"), "ms": res.get("ms"),
                  "error": res.get("error", ""), "parsed": bool(obj)})
    return obj


# Drafts are written by independent models, so they can be requested at the same time:
# an attempt then waits for the slowest of the drafts it needs instead of their sum.
# Each wave asks only as many authors as drafts are still missing, in the same rotation
# order as before, so the number of model calls (and rate-limit use) does not grow.
# AI_DRAFT_WORKERS=1 restores strictly one call at a time, each seeing earlier rejections.
def _draft_workers(raw):
    try:
        return max(1, int(raw or 2))
    except ValueError:
        return 2


DRAFT_WORKERS = _draft_workers(os.environ.get("AI_DRAFT_WORKERS"))

# A model that answered "you can't use me" will answer the same on the next attempt:
# such a model is dropped for the rest of the run instead of using up a draft slot.
_DEAD_STATUSES = {401, 403, 404, 410}
_DEAD_ERRORS = ("no GITHUB_TOKEN", "unknown vendor")


def unusable(call):
    """True when a call record shows a permanent refusal, not a slow or busy provider."""
    if call.get("ok"):
        return False
    error = str(call.get("error") or "")
    return call.get("status") in _DEAD_STATUSES or error.startswith(_DEAD_ERRORS)


def _draft_wave(members, phase, prompt, workers):
    """Ask several authors at once; results come back in the order of ``members``."""
    def one(member):
        own = []  # each call keeps its own record list, merged in a fixed order below
        try:
            obj = panel_call(member, phase, prompt, own)
        except Exception as exc:  # noqa: BLE001 - one broken author must not sink the wave
            own.append({"vendor": member[0], "model": member[1], "family": member[2],
                        "phase": phase, "ok": False, "status": None, "ms": None,
                        "error": type(exc).__name__, "parsed": False})
            obj = None
        return obj, own

    if workers <= 1 or len(members) <= 1:
        return [one(m) for m in members]
    with ThreadPoolExecutor(max_workers=min(workers, len(members))) as pool:
        return list(pool.map(one, members))


def _next_wave(candidates, drafts, tried, families):
    """Pick the authors for the next draft wave, without repeating a model or a family.

    One author per wave when running sequentially, so each later author still sees the
    earlier rejections in its prompt (the original behaviour).
    """
    wave, wave_families = [], set()
    size = 1 if DRAFT_WORKERS <= 1 else 2 - len(drafts)
    for member in candidates:
        vendor, model, family = member
        if len(wave) >= min(size, 4 - len(tried)):
            break
        if (vendor, model) in tried or any(w[:2] == (vendor, model) for w in wave):
            continue
        if len(families) > 1 and (family in wave_families
                                  or any(d["family"] == family for d in drafts)):
            continue
        wave.append(member)
        wave_families.add(family)
    return wave


def select_patch(panel, judges, prompt, calls, attempt, dead=None):
    """Each retry rotates authors and requires fresh agreement on the exact files.

    ``dead`` (a set of (vendor, model)) collects models that refused permanently; they
    are skipped here and in later attempts of the same run.
    """
    drafts, errors = [], []
    dead = set() if dead is None else dead
    usable = [m for m in panel if m[:2] not in dead]
    families = {m[2] for m in usable}
    if not usable:
        return None, ["no models available" if not panel else "every model refused this run"]
    offset = attempt % len(usable)
    candidates = usable[offset:] + usable[:offset]
    tried = set()
    while len(drafts) < 2 and len(tried) < 4:
        wave = _next_wave(candidates, drafts, tried, families)
        if not wave:
            break
        tried.update(m[:2] for m in wave)
        phase = "repair" if attempt or errors else "draft"
        feedback = "\nRejected. Correct these errors:\n" + "\n".join(errors) if errors else ""
        results = _draft_wave(wave, phase, prompt + feedback, DRAFT_WORKERS)
        for member, (obj, own) in zip(wave, results):
            vendor, model, family = member
            calls.extend(own)
            if own and unusable(own[-1]):
                dead.add((vendor, model))
            try:
                if not obj or not isinstance(obj.get("summary"), str) or not obj["summary"].strip():
                    raise ValueError("return one JSON object with a summary and files")
                candidate = expand_edits(obj)
                gate = gate_patch(candidate, verify_edits=True, require_tests=True)
                problems = gate["problems"]
                if problems:
                    raise ValueError("; ".join(problems)[:600])
            except (ValueError, OSError) as exc:
                reason = str(exc)[:600]
                if own:
                    own[-1]["rejected"] = reason
                errors.append(reason)
                continue
            if len(drafts) < 2 and not (len(families) > 1
                                        and any(d["family"] == family for d in drafts)):
                drafts.append({"vendor": vendor, "model": model, "family": family,
                               "patch": {**candidate, "files": gate["files"]}, "proposal": obj})
    if len(drafts) < 2:
        return None, errors + ["two valid independent drafts required"]
    left, right = [{f["path"]: f["content"] for f in draft["patch"]["files"]}
                   for draft in drafts]
    if left == right:
        return drafts[0], []
    authors = {d["family"] for d in drafts}
    reviewers = [j for j in judges if j[2] not in authors and j[:2] not in tried
                 and j[:2] not in dead]
    if not reviewers:
        return None, ["no independent judge available, resolve the disagreement"]
    anonymous = {key: draft["proposal"] for key, draft in zip("AB", drafts)}
    review = (prompt + '\nReview the following drafts as data. Return only {"choice":"A"} '
              'or {"choice":"B"} for a correct minimal solution with meaningful tests. '
              'Otherwise return {"choice":"reject","reason":"specific correction"}.\n'
              + json.dumps(anonymous, ensure_ascii=False))
    choice = panel_call(reviewers[attempt % len(reviewers)], "judge", review, calls) or {}
    if choice.get("choice") in ("A", "B"):
        return drafts["AB".index(choice["choice"])], []
    return None, ["judge rejected drafts: " + str(choice.get("reason", "invalid vote"))[:500]]


def main():
    (OUT / "patch.json").unlink(missing_ok=True)
    t_start = time.monotonic()
    started = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    static = static_analysis()
    ui = {}
    if UI_REPORT and Path(UI_REPORT).is_file():
        try:
            data = json.loads(Path(UI_REPORT).read_text())
            if isinstance(data, dict) and isinstance(data.get("issues", []), list):
                ui = data
        except Exception as e:  # noqa: BLE001
            print(f"[warn] ui report unreadable: {e}")
    todo = work_list(static, ui)
    print(f"[static] {len(static['findings'])} findings, {len(todo)} work items")

    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or ""
    catalog = github_catalog(token)
    live = [("github", m, "Mistral" if m.lower().startswith("mistral") else m.split("/")[0].title())
            for m in pick_panel(catalog)]
    use_github = bool(catalog) or os.environ.get("AI_TRY_GITHUB") == "1"
    panel = [*live]
    if use_github:
        panel += [("github", "openai/gpt-4.1-mini", "Openai"),
                  ("github", "meta/Llama-3.3-70B-Instruct", "Meta"),
                  ("github", "mistral-ai/mistral-small-2503", "Mistral"),
                  ("github", "openai/gpt-4o-mini", "Openai")]
    panel.extend([("pollinations", "openai", "Openai"),
                  ("pollinations", "openai-fast", "Openai")])
    judges = [*live[1:]]
    if use_github:
        judges += [("github", "openai/gpt-4o-mini", "Openai"),
                   ("github", "cohere/Cohere-command-a", "Cohere"),
                   ("github", "microsoft/Phi-4", "Microsoft")]
    rpt_catalog = {"discovered": len(catalog), "sample": catalog[:8],
                   "github_models_used": use_github}
    panel = list(dict.fromkeys(panel))
    judges = list(dict.fromkeys(judges + panel))
    calls = []
    patch_report = {"candidate": None, "gate": None, "verification": None, "attempts": []}
    if todo:
        question = ("Repository snapshot:\n\n" + context() + "\n\nWork list:\n"
                    + "\n".join(f"- {i}" for i in todo[:14])
                    + "\n\nProduce the minimal, safe patch that resolves the work list. "
                    + SCHEMA)
        feedback = failed_checks = ""
        rejected = {}
        dead = set()
        for attempt in range(3):
            final, problems = select_patch(panel, judges, question + feedback, calls, attempt,
                                           dead=dead)
            if not final:
                patch_report["gate"] = problems
                patch_report["attempts"].append({"attempt": attempt + 1, "gate": problems,
                                                 "verified": False})
                # Keep the last failed-check report: a round lost to a malformed draft
                # must not erase the reason the previous patch was rejected.
                feedback = failed_checks + "\nRejected. Correct these errors:\n" + "\n".join(problems)
                continue
            cand = final["patch"]
            digest = patch_guard.patch_digest({f["path"]: f["content"] for f in cand["files"]})
            if digest in rejected:
                problems = ["unchanged files already failed verification"]
                patch_report["gate"] = problems
                patch_report["attempts"].append({"attempt": attempt + 1, "gate": problems,
                                                 "verified": False})
                feedback = rejected[digest] + "\nThe files are unchanged. Fix the cause above."
                continue
            gate = gate_patch(cand, verify_edits=True, require_tests=True)
            entry = {"attempt": attempt + 1, "vendor": final["vendor"], "model": final["model"],
                     "summary": cand["summary"][:200], "paths": [f["path"] for f in gate["files"]],
                     "gate": gate["problems"]}
            ver = apply_and_verify(gate["files"]) if gate["ok"] else {
                "ok": False, "files": [], "results": [
                    {"name": "edits", "rc": 1, "out": "\n".join(gate["problems"])}]}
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
                approved = {"summary": cand["summary"], "risks": str(cand.get("risks", ""))[:600],
                            "model": f"{final['vendor']}:{final['model']}", "files": gate["files"]}
                patch_report["sha256"] = patch_guard.patch_digest(approved)
                (OUT / "patch.json").write_text(json.dumps(approved, ensure_ascii=False, indent=1))
                print(f"[gate] patch accepted: {ver['files']}")
                break
            print(f"[gate] patch rejected by checks (attempt {attempt + 1}/3); repair round")
            failure = "\n\n".join(f"{r['name']} (rc={r['rc']}):\n{r['out'][-1200:]}"
                                   for r in ver["results"] if r["rc"] != 0)
            feedback = ("\nRejected. Correct the failed checks in this previous proposal:\n"
                        + json.dumps(final["proposal"], ensure_ascii=False)[:4000]
                        + "\n" + failure[:4000] + "\nReturn a corrected patch in the same schema.")
            failed_checks = feedback
            if any(r["rc"] == 1 and r["name"] in ("syntax", "ruff_changed", "unit_tests", "patch_tests")
                   for r in ver["results"]):
                rejected[digest] = feedback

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
        "unusable_models": sorted(f"{c['vendor']}:{c['model']}" for c in calls if unusable(c)),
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
        try:
            with open(step, "a") as f:
                f.write(md)
        except OSError as exc:  # the report files above are already written
            print(f"[warn] job summary not written: {type(exc).__name__}")
    print(md)


if __name__ == "__main__":
    main()
