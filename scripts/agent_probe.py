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


def get(url, timeout=20, max_bytes=300000):
    """Retry one transient read inside the original deadline, including its latency."""
    start = time.monotonic()
    result = _get_once(url, timeout, max_bytes)
    if result["status"] in (0, 408, 429, 500, 502, 503, 504):
        delay = result.get("retry_after")
        if delay is None:
            delay = 1
        if delay <= 3 and time.monotonic() - start + delay < timeout:
            time.sleep(delay)
            remaining = timeout - (time.monotonic() - start)
            if remaining > 0:
                result = _get_once(url, remaining, max_bytes)
                result["attempts"] = 2
    result["ms"] = int((time.monotonic() - start) * 1000)
    return result


def _get_once(url, timeout, max_bytes):
    req = urllib.request.Request(url, headers={"User-Agent": UA,
                                              "Accept": "application/json, text/html, */*"})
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
                "ms": int((time.monotonic() - t0) * 1000)}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "status": 0, "body": "", "error": f"{type(e).__name__}: {e}",
                "ms": int((time.monotonic() - t0) * 1000)}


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


def probe_http(entry):
    path = entry["path"]
    url = path if path.startswith("http") else BASE + path
    res = get(url, max_bytes=entry.get("max_bytes", 300000))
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
        res = post_chat(GH_MODELS, {"model": entry["model"], "messages": prompt,
                                    "max_tokens": 8, "temperature": 0},
                        {"Authorization": "Bearer " + token})
    elif vendor == "pollinations":
        res = post_chat(POLLINATIONS, {"model": entry.get("model", "openai"), "messages": prompt,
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
            "tokens": tokens, "error": res.get("error", "") or error}


def measure(entry, probe):
    try:
        return probe(entry)
    except (AttributeError, KeyError, ValueError, TypeError, OSError, RecursionError) as exc:
        name = entry.get("name") if isinstance(entry, dict) else None
        return {"name": name or "invalid entry", "kind": "http" if probe is probe_http else "model",
                "status": 0, "ms": 0, "ok": False, "error": type(exc).__name__}


def run_probes(http_entries, model_entries):
    # Keep manifest order for consumers. Model calls remain sequential for provider quotas.
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda entry: measure(entry, probe_http), http_entries))
    results.extend(measure(entry, probe_model) for entry in model_entries)
    return results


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
    manifest = json.loads(MANIFEST.read_text())
    http_entries = with_live_media(manifest.get("http", []))
    model_entries = manifest.get("models", [])
    results = run_probes(http_entries, model_entries)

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
        "results": results,
        "handoff": handoff_snapshot(results),
    }
    (OUT / "probe-report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1))

    lines = [(f"### 엔드포인트·모델 성능 점검 — {report['up']}/{report['total']} up "
             f"({report['seconds']}s)"), "",
             (f"- 지연: 최소 {report['latency_ms']['min']}ms / 중앙 "
             f"{report['latency_ms']['median']}ms / 최대 {report['latency_ms']['max']}ms"),
             "", "| 프로브 | 종류 | 상태 | 지연 |", "|---|---|---|---|"]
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
        with open(step, "a") as f:
            f.write(md)
    print(f"{report['up']}/{report['total']} up, {report['down']} down, {len(slow)} slow")
    for r in down:
        print(f"  down: {r['name']} {r.get('error', '')}")


if __name__ == "__main__":
    main()
