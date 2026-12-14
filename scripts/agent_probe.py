#!/usr/bin/env python3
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
import statistics
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(os.environ.get("REPO_ROOT") or Path(__file__).resolve().parents[1]).resolve()
OUT = Path(os.environ.get("OUT_DIR", "out"))
OUT.mkdir(parents=True, exist_ok=True)
MANIFEST = Path(os.environ.get("PROBE_MANIFEST") or ROOT / ".github/ci/agent-probes.json")
BASE = (os.environ.get("SITE_BASE") or "https://023a228e.nip.io").rstrip("/")
UA = "hark-auto-agent/1.0 (+github actions)"
GH_MODELS = "https://models.github.ai/inference/chat/completions"
POLLINATIONS = "https://text.pollinations.ai/openai"


def get(url, timeout=20, max_bytes=300000):
    req = urllib.request.Request(url, headers={"User-Agent": UA,
                                              "Accept": "application/json, text/html, */*"})
    t0 = time.monotonic()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body = r.read(max_bytes).decode("utf-8", "replace")
            return {"ok": True, "status": r.status, "body": body,
                    "ms": int((time.monotonic() - t0) * 1000)}
    except urllib.error.HTTPError as e:
        return {"ok": False, "status": e.code, "body": "", "error": f"HTTP {e.code}",
                "ms": int((time.monotonic() - t0) * 1000)}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "status": 0, "body": "", "error": f"{type(e).__name__}: {e}",
                "ms": int((time.monotonic() - t0) * 1000)}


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
            pass
        return {"ok": False, "status": e.code, "body": "", "error": f"HTTP {e.code} {detail[:120]}",
                "ms": int((time.monotonic() - t0) * 1000)}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "status": 0, "body": "", "error": f"{type(e).__name__}: {e}",
                "ms": int((time.monotonic() - t0) * 1000)}


def probe_http(entry):
    path = entry["path"]
    url = path if path.startswith("http") else BASE + path
    res = get(url, max_bytes=entry.get("max_bytes", 300000))
    expect = entry.get("expect") or ""
    shape_ok = bool(expect) and expect in res["body"]
    if entry.get("kind") == "json" and res["ok"]:
        try:
            json.loads(res["body"])
        except Exception:  # noqa: BLE001
            shape_ok = False
    budget = entry.get("budget_ms", 3000)
    return {"name": entry["name"], "kind": "http", "url": url,
            "status": res["status"], "ms": res["ms"],
            "ok": bool(res["ok"]) and res["status"] < 400 and shape_ok,
            "within_budget": res["ms"] <= budget, "budget_ms": budget,
            "expect": expect, "expect_found": shape_ok,
            "error": res.get("error", "")}


def probe_model(entry):
    vendor = entry.get("vendor")
    name = entry["name"]
    # "registry" rows are plain GETs on the site itself (no model call). "kortix" replaced the
    # retired DeerFlow rows on 2026-12-15; "deerflow" stays valid for manifests that still use it.
    if vendor in ("kortix", "deerflow"):
        res = get(BASE + entry["path"])
        return {"name": name, "kind": "registry", "url": BASE + entry["path"],
                "status": res["status"], "ms": res["ms"],
                "ok": bool(res["ok"]) and res["status"] < 400,
                "error": res.get("error", ""), "bytes": len(res["body"])}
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
            reply = (data["choices"][0]["message"].get("content") or "")[:40]
            tokens = (data.get("usage") or {}).get("completion_tokens")
        except Exception:  # noqa: BLE001
            reply = ""
    return {"name": name, "kind": "model", "vendor": vendor, "model": entry.get("model"),
            "status": res["status"], "ms": res["ms"],
            "ok": bool(res["ok"]) and bool(reply), "reply": reply, "body_head": head,
            "tokens": tokens, "error": res.get("error", "") or ("" if reply else "no content")}


def main():
    t0 = time.monotonic()
    manifest = json.loads(MANIFEST.read_text())
    http_entries = manifest.get("http", [])
    model_entries = manifest.get("models", [])
    results = [probe_http(e) for e in http_entries]
    results += [probe_model(e) for e in model_entries]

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
    }
    (OUT / "probe-report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1))

    lines = [f"### 엔드포인트·모델 성능 점검 — {report['up']}/{report['total']} up "
             f"({report['seconds']}s)", "",
             f"- 지연: 최소 {report['latency_ms']['min']}ms / 중앙 "
             f"{report['latency_ms']['median']}ms / 최대 {report['latency_ms']['max']}ms",
             "", "| 프로브 | 종류 | 상태 | 지연 |", "|---|---|---|---|"]
    for r in results:
        lines.append(f"| {r['name']} | {r['kind']} | "
                     f"{'ok' if r['ok'] else 'FAIL ' + str(r.get('error', ''))[:40]} | {r['ms']}ms |")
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
