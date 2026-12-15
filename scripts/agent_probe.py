"""Auto agent · live endpoint + model performance probe (31 targets).

Walks the manifest (default .github/ci/agent-probes.json): 23 live service/worker/tool
endpoints of the jake-agent (Kortix) surface and 8 model/registry endpoints, and records
status, latency and a shape check for each. Model probes send a tiny prompt (max 8 tokens)
so the free tiers are not stressed.

Nothing here can fail the run: a red endpoint is a finding for the aggregate report.
Results: out/probe-report.json (+ a markdown table in the job summary).
"""
import json
import os
import re
import statistics
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from model_rate_limit import retry_after_seconds

ROOT = Path(os.environ.get("REPO_ROOT") or Path(__file__).resolve().parents[1]).resolve()
OUT = Path(os.environ.get("OUT_DIR", "out"))
OUT.mkdir(parents=True, exist_ok=True)
MANIFEST = Path(os.environ.get("PROBE_MANIFEST") or ROOT / ".github/ci/agent-probes.json")
BASE = (os.environ.get("SITE_BASE") or "https://jakebot.v6.army").rstrip("/")
UA = "hark-auto-agent/1.0 (+github actions)"
GH_MODELS = "https://models.github.ai/inference/chat/completions"
POLLINATIONS = "https://text.pollinations.ai/openai"


def get(url, timeout=20, max_bytes=300000, **request):
    """Retry one transient read inside the original deadline, including its latency."""
    start = time.monotonic()
    result = _get_once(url, timeout, max_bytes, **request)
    if result["status"] in (0, 408, 429, 500, 502, 503, 504):
        delay = result.get("retry_after")
        if delay is None:
            delay = 1
        if delay <= 3 and time.monotonic() - start + delay < timeout:
            time.sleep(delay)
            remaining = timeout - (time.monotonic() - start)
            if remaining > 0:
                result = _get_once(url, remaining, max_bytes, **request)
                result["attempts"] = 2
    result["ms"] = int((time.monotonic() - start) * 1000)
    return result


def _get_once(url, timeout, max_bytes, method=None, data=None, headers=None):
    req = urllib.request.Request(url, data=data, method=method,
                                 headers={"User-Agent": UA,
                                          "Accept": "application/json, text/html, */*",
                                          **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body = r.read(max_bytes).decode("utf-8", "replace")
            return {"ok": True, "status": r.status, "body": body}
    except urllib.error.HTTPError as e:
        with e:
            return {"ok": False, "status": e.code, "body": "", "error": f"HTTP {e.code}",
                    "retry_after": retry_after_seconds((e.headers or {}).get("Retry-After"))}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "status": 0, "body": "", "error": f"{type(e).__name__}: {e}"}


def post_chat(url, payload, headers, timeout=60):
    data = json.dumps(payload).encode()
    req = urllib.request.Request(url, data=data, method="POST",
                                 headers={"Content-Type": "application/json",
                                          "User-Agent": UA, **headers})
    t0 = time.monotonic()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body = r.read(120000).decode("utf-8", "replace")
            return {"ok": True, "status": r.status, "body": body,
                    "ms": int((time.monotonic() - t0) * 1000)}
    except urllib.error.HTTPError as e:
        detail = ""
        try:
            detail = e.read(300).decode("utf-8", "replace")
        except Exception:  # noqa: BLE001
            detail = "response body unavailable"
        return {"ok": False, "status": e.code, "body": "", "error": f"HTTP {e.code} {detail[:120]}",
                "retry_after": retry_after_seconds((e.headers or {}).get("Retry-After")),
                "ms": int((time.monotonic() - t0) * 1000)}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "status": 0, "body": "", "error": f"{type(e).__name__}: {e}",
                "ms": int((time.monotonic() - t0) * 1000)}


def post_chat_patient(url, payload, headers, timeout=60, sleep=time.sleep):
    """One more try for a cold-starting or rate-limited model (429/503, wait <= 3s)."""
    res = post_chat(url, payload, headers, timeout)
    delay = res.get("retry_after")
    delay = 1 if delay is None else delay
    if res["status"] in (429, 503) and delay <= 3:
        sleep(delay)
        first_ms = res["ms"]
        res = post_chat(url, payload, headers, timeout)
        res.update(attempts=2, first_ms=first_ms)
    return res


def diagnose(row):
    """Name the most likely cause of a row's state so the report can be acted on unread."""
    if not isinstance(row, dict):
        return "invalid"
    status = row.get("status")
    status = status if isinstance(status, int) and not isinstance(status, bool) else 0
    if row.get("ok"):
        if (row.get("attempts") or 1) > 1:
            return "cold_start"
        return "slow" if row.get("within_budget") is False else "ok"
    error = str(row.get("error") or "")
    if error.startswith("no ") and status == 0:
        return "not_configured"
    if status == 0:
        return "timeout" if "timed out" in error.lower() or "Timeout" in error else "unreachable"
    if status == 429:
        return "rate_limited"
    if status in (401, 403):
        return "auth"
    if status == 404:
        return "not_found"
    if status in (502, 503, 504):
        return "upstream_unavailable"
    if status >= 500:
        return "server_error"
    return "shape_mismatch" if status < 400 else "client_error"


def benchmark(results):
    """Model rows that answered, fastest first, with completion tokens per second."""
    rows = []
    for r in results:
        if not isinstance(r, dict) or r.get("kind") != "model" or not r.get("ok"):
            continue
        ms, tokens = r.get("ms"), r.get("tokens")
        if isinstance(ms, bool) or not isinstance(ms, (int, float)) or ms < 0:
            continue
        valid = isinstance(tokens, (int, float)) and not isinstance(tokens, bool) and tokens >= 0
        rows.append({"name": r.get("name"), "model": r.get("model"), "ms": ms,
                     "tokens": tokens if valid else None,
                     "tokens_per_s": round(tokens * 1000 / ms, 1) if valid and ms else None})
    return sorted(rows, key=lambda row: row["ms"])


def load_manifest(path=None):
    """(http, models) entry lists; a missing or malformed manifest still probes the stream."""
    try:
        manifest = json.loads(Path(path or MANIFEST).read_text())
    except (OSError, ValueError, RecursionError) as exc:
        print(f"[warn] probe manifest unusable: {type(exc).__name__}")
        manifest = {}
    if not isinstance(manifest, dict):
        manifest = {}
    http, models = manifest.get("http"), manifest.get("models")
    return (with_live_media(http if isinstance(http, list) else []),
            models if isinstance(models, list) else [])


# The player page stays 200 while its stream is dead, so the stream gets its own row.
LIVE_MEDIA = ({"name": "mc-live-health", "path": "/mc/live/health", "kind": "json",
               "expect": "ok", "truthy": ["ok"], "max": {"age_s": 6}, "budget_ms": 3000},)


def with_live_media(entries):
    """Append the built-in stream rows unless the manifest already names them."""
    entries = list(entries) if isinstance(entries, list) else []
    named = {e.get("name") for e in entries if isinstance(e, dict)}
    return entries + [dict(e) for e in LIVE_MEDIA if e["name"] not in named]


def _json_rules_hold(data, entry):
    """Optional manifest rules: "truthy" keys and numeric "max" limits (null passes)."""
    truthy, limits = entry.get("truthy") or (), entry.get("max") or {}
    if not truthy and not limits:
        return True
    if not isinstance(data, dict) or not all(data.get(key) for key in truthy):
        return False
    for key, limit in limits.items():
        value = data.get(key)
        if value is not None and (isinstance(value, bool) or not isinstance(value, (int, float))
                                  or not value <= limit):
            return False
    return True


def request_options(entry, environ=None):
    """Optional manifest keys "method", "body" (JSON) and "auth_env" as get() keywords.

    "auth_env" names the variable holding a bearer token. Its value never reaches the report.
    """
    environ = os.environ if environ is None else environ
    options, headers = {}, {}
    method = entry.get("method")
    if isinstance(method, str) and method.strip():
        options["method"] = method.strip().upper()
    if entry.get("body") is not None:
        options["data"] = json.dumps(entry["body"]).encode()
        options.setdefault("method", "POST")
        headers["Content-Type"] = "application/json"
    name = entry.get("auth_env")
    token = (environ.get(name) or "").strip() if isinstance(name, str) and name else ""
    if token:
        headers["Authorization"] = "Bearer " + token
    if headers:
        options["headers"] = headers
    return options, bool(token)


def probe_http(entry):
    path = entry["path"]
    url = path if path.startswith("http") else BASE + path
    options, signed = request_options(entry)
    res = get(url, max_bytes=entry.get("max_bytes", 300000), **options)
    gate = entry.get("expect_status")
    if isinstance(gate, int) and not isinstance(gate, bool) and not signed:
        # Without a token the route can only prove it is mounted: the expected refusal is
        # healthy, while 404/502/503 there means the feature behind it is unreachable.
        alive = res["status"] == gate
        budget = entry.get("budget_ms", 3000)
        return {"name": entry["name"], "kind": "http", "url": url, "status": res["status"],
                "ms": res["ms"], "ok": alive, "gated": True,
                "within_budget": res["ms"] <= budget, "budget_ms": budget,
                "expect": f"HTTP {gate}", "expect_found": alive,
                "attempts": res.get("attempts", 1),
                "error": "" if alive else f"expected HTTP {gate}, got {res['status']}"}
    expect = entry.get("expect") or ""
    shape_ok = bool(res["body"].strip()) and expect in res["body"]
    if entry.get("kind") == "json" and res["ok"]:
        try:
            shape_ok = shape_ok and _json_rules_hold(json.loads(res["body"]), entry)
        except Exception:  # noqa: BLE001
            shape_ok = False
    budget = entry.get("budget_ms", 3000)
    return {"name": entry["name"], "kind": "http", "url": url,
            "status": res["status"], "ms": res["ms"],
            "ok": bool(res["ok"]) and res["status"] < 400 and shape_ok,
            "within_budget": res["ms"] <= budget, "budget_ms": budget,
            "expect": expect, "expect_found": shape_ok,
            "attempts": res.get("attempts", 1),
            "error": res.get("error", "") or ("" if shape_ok else "unexpected response format")}


def probe_model(entry):
    vendor = entry.get("vendor")
    name = entry["name"]
    # "registry" rows are plain GETs on the site itself (no model call). "kortix" replaced the
    # retired DeerFlow rows on 2026-12-15; "deerflow" stays valid for manifests that still use it.
    if vendor in ("kortix", "deerflow"):
        res = get(BASE + entry["path"])
        row = {"name": name, "kind": "registry", "url": BASE + entry["path"],
                "status": res["status"], "ms": res["ms"],
                "ok": bool(res["ok"]) and res["status"] < 400,
                "error": res.get("error", ""), "bytes": len(res["body"])}
        if row["ok"] and entry["path"] == "/relay/api/state":
            try:
                state = json.loads(res["body"])
                row.update(tasks_total=state["stats"]["tasks_total"],
                           progress_pct=state["overall_progress_pct"])
            except (ValueError, KeyError, TypeError, RecursionError):
                row.update(ok=False, error="invalid relay state")
        return row
    prompt = [{"role": "user", "content": "Reply with one word: ok"}]
    if vendor == "github":
        token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or ""
        if not token:
            return {"name": name, "kind": "model", "ok": False, "ms": 0,
                    "error": "no GITHUB_TOKEN", "status": 0}
        res = post_chat_patient(GH_MODELS, {"model": entry["model"], "messages": prompt,
                                    "max_tokens": 8, "temperature": 0},
                        {"Authorization": "Bearer " + token})
    elif vendor == "pollinations":
        res = post_chat_patient(POLLINATIONS, {"model": entry.get("model", "openai"), "messages": prompt,
                                       "max_tokens": 8, "temperature": 0,
                                       "referrer": "hark-empire-auto-agent"}, {})
    else:
        return {"name": name, "kind": "model", "ok": False, "ms": 0,
                "error": f"unknown vendor {vendor}", "status": 0}
    reply, tokens, head = "", None, (res.get("body") or "")[:240].replace("\n", " ")
    if res["ok"]:
        try:
            data = json.loads(res["body"])
            content = data["choices"][0]["message"].get("content")
            reply = content.strip()[:40] if isinstance(content, str) else ""
            tokens = (data.get("usage") or {}).get("completion_tokens")
        except Exception:  # noqa: BLE001
            reply = ""
    valid = reply.lower() == "ok"
    error = "" if valid else ("unexpected reply" if reply else "no content")
    return {"name": name, "kind": "model", "vendor": vendor, "model": entry.get("model"),
            "status": res["status"], "ms": res["ms"],
            "ok": bool(res["ok"]) and valid, "reply": reply, "body_head": head,
            "attempts": res.get("attempts", 1),
            "tokens": tokens, "error": res.get("error", "") or error}


def measure(entry, probe):
    try:
        return probe(entry)
    except (AttributeError, KeyError, ValueError, TypeError, OSError, RecursionError) as exc:
        name = entry.get("name") if isinstance(entry, dict) else None
        return {"name": name or "invalid entry", "kind": "http" if probe is probe_http else "model",
                "status": 0, "ms": 0, "ok": False, "error": type(exc).__name__}


def _vendor_lane(entry):
    vendor = entry.get("vendor") if isinstance(entry, dict) else None
    return vendor if isinstance(vendor, str) else ""


def run_probes(http_entries, model_entries):
    """Probe everything and return rows in manifest order (http rows first).

    Model calls stay sequential *within* a provider so its free-tier quota is not burst,
    but different providers no longer wait for each other: a slow cold start on one
    vendor used to add its full timeout to every probe queued behind it.
    """
    http_entries, model_entries = list(http_entries), list(model_entries)
    lanes = {}
    for index, entry in enumerate(model_entries):
        lanes.setdefault(_vendor_lane(entry), []).append(index)
    models = [None] * len(model_entries)

    def run_lane(indexes):
        for index in indexes:
            models[index] = measure(model_entries[index], probe_model)

    with ThreadPoolExecutor(max_workers=4) as pool, \
            ThreadPoolExecutor(max_workers=max(1, len(lanes))) as lane_pool:
        lane_jobs = [lane_pool.submit(run_lane, indexes) for indexes in lanes.values()]
        results = list(pool.map(lambda entry: measure(entry, probe_http), http_entries))
        for job in lane_jobs:
            job.result()
    return results + models


def handoff_snapshot(results):
    state = next((r for r in results if "tasks_total" in r), None)
    if state is None:
        return None
    response = get(BASE + "/relay/handoff.md")
    count = re.search(r"총\s*([0-9]+)개", response["body"])
    total = int(count[1]) if count else None
    return {"ok": response["ok"] and total == state["tasks_total"], "handoff_tasks": total,
            "state_tasks": state["tasks_total"], "progress_pct": state["progress_pct"]}


def main():
    t0 = time.monotonic()
    http_entries, model_entries = load_manifest()
    results = run_probes(http_entries, model_entries)
    causes = {}
    for r in results:
        r["diagnosis"] = diagnose(r)
        causes[r["diagnosis"]] = causes.get(r["diagnosis"], 0) + 1

    lat = [r["ms"] for r in results if r["ok"]]
    down = [r for r in results if not r["ok"]]
    slow = [r for r in results if r.get("within_budget") is False]
    report = {
        "kind": "probe",
        "base": BASE,
        "total": len(results),
        "up": len(results) - len(down),
        "down": len(down),
        "slow": len(slow),
        "latency_ms": {"min": min(lat) if lat else None,
                       "median": round(statistics.median(lat)) if lat else None,
                       "max": max(lat) if lat else None},
        "seconds": round(time.monotonic() - t0, 1),
        "checked_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "diagnosis": causes,
        "benchmark": benchmark(results),
        "results": results,
        "handoff": handoff_snapshot(results),
    }
    (OUT / "probe-report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1))

    lines = [(f"### 엔드포인트·모델 성능 점검 — {report['up']}/{report['total']} up "
             f"({report['seconds']}s)"), "",
             (f"- 지연: 최소 {report['latency_ms']['min']}ms / 중앙 "
             f"{report['latency_ms']['median']}ms / 최대 {report['latency_ms']['max']}ms"),
             "", "| 프로브 | 종류 | 상태 | 지연 |", "|---|---|---|---|"]
    lines.insert(3, "- 자가진단: " + ", ".join(f"{k} {v}" for k, v in sorted(causes.items())))
    for r in results:
        lines.append(f"| {r['name']} | {r['kind']} | "
                     f"{'ok' if r['ok'] else 'FAIL ' + str(r.get('error', ''))[:40]} | {r['ms']}ms |")
    handoff = report["handoff"]
    if handoff:
        lines.append(f"\n인수인계 {'일치' if handoff['ok'] else '확인 필요'} · "
                     f"문서 {handoff['handoff_tasks']}건 / API {handoff['state_tasks']}건 · "
                     f"진행률 {handoff['progress_pct']}%")
    md = "\n".join(lines) + "\n"
    (OUT / "probe-result.md").write_text(md)
    step = os.environ.get("GITHUB_STEP_SUMMARY")
    if step:
        try:
            with open(step, "a") as f:
                f.write(md)
        except OSError as exc:
            print(f"[warn] job summary unavailable: {type(exc).__name__}")
    print(f"{report['up']}/{report['total']} up, {report['down']} down, {len(slow)} slow")
    for r in down:
        print(f"  down: {r['name']} {r.get('error', '')}")


if __name__ == "__main__":
    main()
