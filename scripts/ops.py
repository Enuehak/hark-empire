"""보안·인프라부: URL targets -> uptime/latency/TLS checks. Repo targets (github URL[#branch], or 'self' = this repo)
-> pip-audit, npm audit, gitleaks (redacted), docker build test (no push)."""
import json, os, re, socket, ssl, subprocess, time, pathlib, statistics, datetime, urllib.parse
from common import OUT, TASK, TARGETS, finish
LOGS = OUT / "logs"; LOGS.mkdir(exist_ok=True)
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
                res["tls_expires"] = exp.isoformat(); res["tls_days_left"] = (exp - datetime.datetime.utcnow()).days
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
        vulns = 0
        for q in reqs or [str(P)]:
            arg = f"-r {q}" if q.endswith(".txt") else q
            rc, _, out = sh(f"pip-audit {arg} -f json --progress-spinner off", log=f"{name}_pip_audit_{len(str(vulns))}.log", timeout=600)
            try: vulns += sum(len(dep.get("vulns", [])) for dep in json.loads(out[out.find("{"):]).get("dependencies", []))
            except Exception: pass
        r["pip_audit_vulns"] = vulns
    locks = [x for x in P.rglob("package-lock.json") if "node_modules" not in str(x)][:3]
    if locks:
        tot = {}
        for l in locks:
            rc, _, out = sh("npm audit --json --package-lock-only", cwd=str(l.parent), log=f"{name}_npm_audit.log", timeout=300)
            try:
                for k, v in json.loads(out).get("metadata", {}).get("vulnerabilities", {}).items(): tot[k] = tot.get(k, 0) + v
            except Exception: pass
        r["npm_audit"] = tot
    dfs = [x for x in P.rglob("Dockerfile") if "node_modules" not in str(x)][:2]
    for i, df in enumerate(dfs):
        rc, s, _ = sh(f"docker build -q -f {df} -t empire-test-{i} {df.parent}", log=f"{name}_docker_{i}.log", timeout=1500)
        r.setdefault("docker_build", []).append({"dockerfile": str(df.relative_to(P)), "ok": rc == 0, "secs": s})
    return r
md, data = [], []
for t in TARGETS or ["self"]:
    is_repo = t == "self" or bool(re.match(r"https?://(www\.)?github\.com/[^/]+/[^/#]+/?(#.*)?$", t)) or t.endswith(".git")
    if is_repo:
        r = repo_scan(t); data.append(r); md += [f"## Repo scan: {t}"] + [f"- {k}: {v}" for k, v in r.items() if k != "target"] + [""]
    else:
        r = http_check(t); data.append(r)
        md += [f"## HTTP: {t}", f"- up {r['up']}/{r['n']} codes {' '.join(r['codes'])}",
               f"- total median {r.get('total_ms_median')} ms, max {r.get('total_ms_max')} ms, TTFB median {r.get('ttfb_ms_median')} ms",
               f"- TLS: {r.get('tls_days_left', r.get('tls_error'))} days left" if t.startswith("https") else "- TLS: n/a", ""]
md.append("Logs/reports (secrets redacted): artifact `logs/`.")
finish("ops", "보안·인프라부 Security/Infra", md, data)
bad = any(isinstance(x, dict) and x.get("up") == 0 for x in data)
raise SystemExit(1 if bad else 0)
