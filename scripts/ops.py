"""보안·인프라부: URL targets -> uptime/latency/TLS checks. Repo targets (github URL[#branch], or 'self' = this repo)
-> pip-audit, npm audit, gitleaks (redacted), docker build test (no push)."""
import json, math, os, re, socket, ssl, subprocess, time, pathlib, statistics, datetime, urllib.parse
from common import OUT, TASK, TARGETS, finish
LOGS = OUT / "logs"; LOGS.mkdir(exist_ok=True)
TLS_WARN_DAYS = 14  # 인증서 만료 D-14 이내면 경고


def tls_days_left(not_after, now=None):
    """만료까지 남은 일수(내림). naive/aware datetime 을 모두 받아 UTC naive 로 맞춰 비교한다."""
    now = now or datetime.datetime.now(datetime.timezone.utc)
    if now.tzinfo is not None:
        now = now.astimezone(datetime.timezone.utc).replace(tzinfo=None)
    if not_after.tzinfo is not None:
        not_after = not_after.astimezone(datetime.timezone.utc).replace(tzinfo=None)
    return (not_after - now).days


def tls_status(days_left, warn_days=TLS_WARN_DAYS):
    """ok / warn(D-14 이내) / expired(0일 미만) / unknown(값 없음·숫자 아님·무한/NaN)."""
    if isinstance(days_left, bool) or not isinstance(days_left, (int, float)):
        return "unknown"
    if not math.isfinite(days_left):
        # NaN 은 모든 비교가 False 라 조용히 ok 로 새어 나간다. 모르는 값은 모른다고 남긴다.
        return "unknown"
    if days_left < 0:
        return "expired"
    return "warn" if days_left <= warn_days else "ok"


def tls_line(res):
    """마크다운 한 줄. 정상이면 기존 문구('N days left')를 그대로 쓴다."""
    if "tls_days_left" not in res:
        return f"- TLS: error: {res.get('tls_error', 'unknown')}"
    days, status = res["tls_days_left"], res.get("tls_status") or tls_status(res["tls_days_left"])
    if status == "unknown":
        return f"- TLS: unknown ({days})"
    if status == "expired":
        return f"- TLS: 🚨 만료됨 ({days} days left)"
    if status == "warn":
        return f"- TLS: ⚠️ 만료 임박 D-{days} (기준 {TLS_WARN_DAYS}일 이내)"
    return f"- TLS: {days} days left"


def parse_pip_audit(out):
    """pip-audit JSON 출력 → {vulns, packages, parsed}. 깨진 출력은 parsed=False 로 드러낸다(조용히 0건으로 세지 않음)."""
    try:
        deps = json.loads(out[out.find("{"):]).get("dependencies", [])
        return {"vulns": sum(len(d.get("vulns", [])) for d in deps), "packages": len(deps), "parsed": True}
    except Exception:
        return {"vulns": 0, "packages": 0, "parsed": False}


def parse_npm_audit(out):
    """npm audit --json 출력 → {counts: {심각도: 건수}, parsed}. metadata 가 없거나 JSON 이 깨지면 parsed=False."""
    try:
        meta = json.loads(out).get("metadata", {}).get("vulnerabilities")
        if not isinstance(meta, dict):
            return {"counts": {}, "parsed": False}
        return {"counts": {k: v for k, v in meta.items() if isinstance(v, int) and not isinstance(v, bool)}, "parsed": True}
    except Exception:
        return {"counts": {}, "parsed": False}
def sh(cmd, cwd=None, log=None, timeout=900):
    t0 = time.time()
    try: p = subprocess.run(cmd, shell=True, cwd=cwd, capture_output=True, text=True, timeout=timeout); rc, out = p.returncode, p.stdout + p.stderr
    except subprocess.TimeoutExpired: rc, out = 124, "timeout"
    if log: (LOGS / log).write_text(out[-200000:])
    return rc, int(time.time() - t0), out
def http_check(url, n=5):
    samples, codes = [], []
    for _ in range(n):
        rc, _, out = sh(f"curl -sS -o /dev/null -m 20 -w '%{{http_code}} %{{time_namelookup}} %{{time_connect}} %{{time_appconnect}} %{{time_starttransfer}} %{{time_total}}' '{url}'", timeout=30)
        parts = out.split()
        if rc == 0 and len(parts) == 6:
            codes.append(parts[0]); samples.append({k: float(v) * 1000 for k, v in zip(["dns", "connect", "tls", "ttfb", "total"], parts[1:])})
        else: codes.append("ERR"); 
        time.sleep(0.5)
    res = {"url": url, "codes": codes, "up": sum(c.startswith(("2", "3")) for c in codes), "n": n}
    if samples:
        tot = [s["total"] for s in samples]; res.update(total_ms_median=round(statistics.median(tot)), total_ms_max=round(max(tot)), ttfb_ms_median=round(statistics.median(s["ttfb"] for s in samples)))
    u = urllib.parse.urlparse(url)
    if u.scheme == "https":
        try:
            ctx = ssl.create_default_context()
            with socket.create_connection((u.hostname, u.port or 443), timeout=10) as s, ctx.wrap_socket(s, server_hostname=u.hostname) as ss:
                exp = datetime.datetime.strptime(ss.getpeercert()["notAfter"], "%b %d %H:%M:%S %Y %Z")
                res["tls_expires"] = exp.isoformat(); res["tls_days_left"] = tls_days_left(exp); res["tls_status"] = tls_status(res["tls_days_left"])
        except Exception as e: res["tls_error"] = str(e)[:200]
    return res
def repo_scan(t):
    if t == "self": d, name = os.environ.get("GITHUB_WORKSPACE", "."), "self"
    else:
        repo, _, br = t.partition("#"); name = re.sub(r"[^a-zA-Z0-9]+", "_", repo.split("/")[-1])[:40]; d = f"/tmp/{name}"
        tok = os.environ.get("EMPIRE_PAT", "")
        url = repo.replace("https://", f"https://x-access-token:{tok}@") if tok and "github.com" in repo else repo
        rc, _, _ = sh(f"git clone {'-b ' + br if br else ''} '{url}' {d}", log=f"{name}_clone.log", timeout=300)
        if rc: return {"target": t, "error": "clone failed (private repo needs EMPIRE_PAT secret)"}
    r = {"target": t}; P = pathlib.Path(d)
    rc, s, out = sh(f"gitleaks detect --source {d} --redact --no-banner --report-format json --report-path {LOGS}/{name}_gitleaks.json", log=f"{name}_gitleaks.log", timeout=600)
    try: r["gitleaks_findings"] = len(json.loads(pathlib.Path(f"{LOGS}/{name}_gitleaks.json").read_text() or "[]"))
    except Exception: r["gitleaks_findings"] = None
    r["gitleaks_rc"] = rc
    reqs = [str(x) for x in P.rglob("requirements*.txt") if "node_modules" not in str(x)][:5]
    if reqs or (P / "pyproject.toml").exists():
        vulns = 0; unparsed = 0
        for q in reqs or [str(P)]:
            arg = f"-r {q}" if q.endswith(".txt") else q
            rc, _, out = sh(f"pip-audit {arg} -f json --progress-spinner off", log=f"{name}_pip_audit_{len(str(vulns))}.log", timeout=600)
            pa = parse_pip_audit(out); vulns += pa["vulns"]; unparsed += 0 if pa["parsed"] else 1
        r["pip_audit_vulns"] = vulns
        if unparsed: r["pip_audit_unparsed"] = unparsed
    locks = [x for x in P.rglob("package-lock.json") if "node_modules" not in str(x)][:3]
    if locks:
        tot = {}
        for l in locks:
            rc, _, out = sh("npm audit --json --package-lock-only", cwd=str(l.parent), log=f"{name}_npm_audit.log", timeout=300)
            na = parse_npm_audit(out)
            for k, v in na["counts"].items(): tot[k] = tot.get(k, 0) + v
            if not na["parsed"]: tot["unparsed"] = tot.get("unparsed", 0) + 1
        r["npm_audit"] = tot
    dfs = [x for x in P.rglob("Dockerfile") if "node_modules" not in str(x)][:2]
    for i, df in enumerate(dfs):
        rc, s, _ = sh(f"docker build -q -f {df} -t empire-test-{i} {df.parent}", log=f"{name}_docker_{i}.log", timeout=1500)
        r.setdefault("docker_build", []).append({"dockerfile": str(df.relative_to(P)), "ok": rc == 0, "secs": s})
    return r
def main():
    md, data = [], []
    for t in TARGETS or ["self"]:
        is_repo = t == "self" or bool(re.match(r"https?://(www\.)?github\.com/[^/]+/[^/#]+/?(#.*)?$", t)) or t.endswith(".git")
        if is_repo:
            r = repo_scan(t); data.append(r); md += [f"## Repo scan: {t}"] + [f"- {k}: {v}" for k, v in r.items() if k != "target"] + [""]
        else:
            r = http_check(t); data.append(r)
            md += [f"## HTTP: {t}", f"- up {r['up']}/{r['n']} codes {' '.join(r['codes'])}",
                   f"- total median {r.get('total_ms_median')} ms, max {r.get('total_ms_max')} ms, TTFB median {r.get('ttfb_ms_median')} ms",
                   tls_line(r) if t.startswith("https") else "- TLS: n/a", ""]
    md.append("Logs/reports (secrets redacted): artifact `logs/`.")
    finish("ops", "보안·인프라부 Security/Infra", md, data)
    bad = any(isinstance(x, dict) and x.get("up") == 0 for x in data)
    raise SystemExit(1 if bad else 0)


if __name__ == "__main__":
    main()
