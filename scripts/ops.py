"""보안·인프라부: URL targets -> uptime/latency/TLS checks. Repo targets (github URL[#branch], or 'self' = this repo)
-> pip-audit, npm audit, gitleaks (redacted), docker build test (no push)."""
import datetime
import hashlib
import json
import math
import os
import pathlib
import re
import shlex
import shutil
import socket
import ssl
import statistics
import tempfile
import time
import urllib.parse

from common import OUT, TARGETS, clone_url, finish, forget_clone_token, run_command

LOGS = OUT / "logs"; LOGS.mkdir(exist_ok=True)
UTC = datetime.timezone(datetime.timedelta(0))  # Also works on Python 3.10.
TLS_WARN_DAYS = 14  # 인증서 만료 D-14 이내면 경고


def tls_days_left(not_after, now=None):
    """만료까지 남은 일수(내림). naive/aware datetime 을 모두 받아 UTC naive 로 맞춰 비교한다."""
    now = now or datetime.datetime.now(UTC)
    if now.tzinfo is not None:
        now = now.astimezone(UTC).replace(tzinfo=None)
    if not_after.tzinfo is not None:
        not_after = not_after.astimezone(UTC).replace(tzinfo=None)
    return (not_after - now).days


def tls_status(days_left, warn_days=TLS_WARN_DAYS):
    """ok / warn(D-14 이내) / expired(0일 미만) / unknown(값 없음·숫자 아님)."""
    if isinstance(days_left, bool) or not isinstance(days_left, (int, float)):
        return "unknown"
    if days_left < 0:
        return "expired"
    return "warn" if days_left <= warn_days else "ok"


def tls_line(res):
    """마크다운 한 줄. 정상이면 기존 문구('N days left')를 그대로 쓴다."""
    if "tls_days_left" not in res:
        if res.get("tls_status") == "expired":
            return f"- TLS: 🚨 만료됨 ({res.get('tls_error', 'certificate has expired')})"
        return f"- TLS: error: {res.get('tls_error', 'unknown')}"
    days, status = res["tls_days_left"], res.get("tls_status") or tls_status(res["tls_days_left"])
    if status == "expired":
        return f"- TLS: 🚨 만료됨 ({days} days left)"
    if status == "warn":
        return f"- TLS: ⚠️ 만료 임박 D-{days} (기준 {TLS_WARN_DAYS}일 이내)"
    return f"- TLS: {days} days left"


def parse_pip_audit(out):
    """pip-audit JSON 출력 → {vulns, packages, parsed}. 깨진 출력은 parsed=False 로 드러낸다(조용히 0건으로 세지 않음)."""
    try:
        # raw_decode: pip-audit 의 stderr 요약("No known vulnerabilities found")이 뒤에 붙어도 읽는다.
        deps = json.JSONDecoder().raw_decode(out[out.index("{"):])[0].get("dependencies", [])
        return {"vulns": sum(len(d.get("vulns", [])) for d in deps), "packages": len(deps), "parsed": True}
    except (AttributeError, ValueError, TypeError):
        return {"vulns": 0, "packages": 0, "parsed": False}


def parse_npm_audit(out):
    """npm audit --json 출력 → {counts: {심각도: 건수}, parsed}. metadata 가 없거나 JSON 이 깨지면 parsed=False."""
    try:
        meta = json.JSONDecoder().raw_decode(out[out.index("{"):])[0].get("metadata", {}).get("vulnerabilities")
        if not isinstance(meta, dict):
            return {"counts": {}, "parsed": False}
        return {"counts": {k: v for k, v in meta.items() if isinstance(v, int) and not isinstance(v, bool)}, "parsed": True}
    except (AttributeError, ValueError, TypeError):
        return {"counts": {}, "parsed": False}
def sh(cmd, cwd=None, log=None, timeout=900, untrusted=False):
    t0 = time.time()
    extra = {"untrusted": True} if untrusted else {}  # 기본 호출은 예전 시그니처 그대로(목 객체 호환)
    rc, out = run_command(cmd, cwd=cwd, timeout=timeout, **extra)  # 그룹 단위 타임아웃 + 토큰 가림
    if log: (LOGS / log).write_text(out[-200000:], encoding="utf-8", errors="replace")
    return rc, int(time.time() - t0), out
def http_check(url, n=5):
    samples, codes = [], []
    for _ in range(n):
        rc, _, out = sh(f"curl -sS -o /dev/null -m 20 -w '%{{http_code}} %{{time_namelookup}} %{{time_connect}} %{{time_appconnect}} %{{time_starttransfer}} %{{time_total}}' {shlex.quote(url)}", timeout=30)
        parts = out.split()
        if rc == 0 and len(parts) == 6:
            codes.append(parts[0]); samples.append({k: float(v) * 1000 for k, v in zip(["dns", "connect", "tls", "ttfb", "total"], parts[1:])})
        else: codes.append("ERR")
        if len(codes) < n: time.sleep(0.5)  # 마지막 표본 뒤에는 쉬지 않는다
    res = {"url": url, "codes": codes, "up": sum(c.startswith(("2", "3")) for c in codes), "n": n}
    if samples:
        tot = [s["total"] for s in samples]; res.update(total_ms_median=round(statistics.median(tot)), total_ms_max=round(max(tot)), ttfb_ms_median=round(statistics.median(s["ttfb"] for s in samples)))
    u = urllib.parse.urlparse(url)
    if u.scheme == "https":
        res.update(tls_probe(u.hostname, u.port or 443))
    return res


X509_V_ERR_CERT_HAS_EXPIRED = 10


def cert_expiry(not_after):
    """getpeercert()["notAfter"] → naive UTC datetime. ssl 의 파서라 로캘(%b 월 이름)에 휘둘리지 않는다."""
    return datetime.datetime.fromtimestamp(ssl.cert_time_to_seconds(not_after), UTC).replace(tzinfo=None)


def tls_probe(host, port, connect=socket.create_connection):
    """TLS 만료 정보. 검증 단계에서 '만료됨'으로 거부된 인증서도 오류가 아니라 expired 로 보고한다.

    예전에는 기본 컨텍스트가 만료 인증서를 핸드셰이크에서 거부해 tls_error 만 남았고,
    그래서 🚨 만료됨 경고가 정작 만료된 사이트에서는 한 번도 나오지 않았다.
    """
    try:
        ctx = ssl.create_default_context()
        with connect((host, port), timeout=10) as raw, ctx.wrap_socket(raw, server_hostname=host) as tls:
            exp = cert_expiry(tls.getpeercert()["notAfter"])
            days = tls_days_left(exp)
            return {"tls_expires": exp.isoformat(), "tls_days_left": days, "tls_status": tls_status(days)}
    except ssl.SSLCertVerificationError as e:
        out = {"tls_error": str(e)[:200]}
        if getattr(e, "verify_code", None) == X509_V_ERR_CERT_HAS_EXPIRED:
            out["tls_status"] = "expired"
        return out
    except (OSError, ValueError, KeyError, TypeError) as e:
        return {"tls_error": str(e)[:200]}


def target_tag(t):
    """타깃 문자열의 8자 해시 — 이름만 같은 다른 저장소와 클론 경로·로그·docker 태그가 겹치지 않게 한다."""
    return hashlib.sha1(str(t).encode("utf-8")).hexdigest()[:8]


def clone_failure(out):
    """The last meaningful line of git's own error, instead of guessing that it was a token."""
    lines = [ln.strip() for ln in str(out or "").splitlines() if ln.strip()]
    reason = next((ln for ln in reversed(lines) if ln.lower().startswith(("fatal:", "error:", "remote:"))),
                  lines[-1] if lines else "")
    hint = " (a private repo needs the EMPIRE_PAT secret)" if not os.environ.get("EMPIRE_PAT") else ""
    return f"clone failed: {reason[:200] or 'no output'}{hint}"


def repo_scan(t):
    tag = target_tag(t)
    if t == "self":
        return scan_tree(t, os.environ.get("GITHUB_WORKSPACE", "."), "self", tag)
    repo, _, br = t.partition("#"); name = f"{re.sub(r'[^a-zA-Z0-9]+', '_', repo.split('/')[-1])[:40]}-{tag}"
    # A fresh private directory per scan: a fixed /tmp/<name> made the second scan of the same
    # target fail ("already exists"), and it was never removed, so docker build contexts and
    # clones piled up on the runner's disk across targets.
    d = tempfile.mkdtemp(prefix=f"{name}-")
    try:
        tok = os.environ.get("EMPIRE_PAT", "")
        url = clone_url(repo, tok)
        rc, _, out = sh(f"git clone {'-b ' + shlex.quote(br) if br else ''} {shlex.quote(url)} {shlex.quote(d)}", log=f"{name}_clone.log", timeout=300)
        if rc: return {"target": t, "error": clone_failure(out)}
        # 토큰이 든 URL 이 클론의 .git/config 에 남으면 docker build 컨텍스트(COPY . .)나
        # 이후 산출물로 새어 나간다. 클론 직후 토큰 없는 주소로 되돌리고, 못 하면 검사를 멈춘다.
        if url != repo and not forget_clone_token(sh, d, repo, log=f"{name}_remote.log"):
            return {"target": t, "error": "could not remove the token from the clone's remote URL"}
        return scan_tree(t, d, name, tag)
    finally:
        shutil.rmtree(d, ignore_errors=True)


def scan_tree(t, d, name, tag):
    r = {"target": t}; P = pathlib.Path(d)
    report_path = pathlib.Path(f"{LOGS}/{name}_gitleaks.json")
    try:
        before = report_path.stat()
        stale_stamp = (before.st_mtime_ns, before.st_size)
    except OSError:
        stale_stamp = None
    rc, s, out = sh(f"gitleaks detect --source {shlex.quote(str(d))} --redact --no-banner --report-format json --report-path {LOGS}/{name}_gitleaks.json", log=f"{name}_gitleaks.log", timeout=600, untrusted=True)
    try:
        after = report_path.stat()
        # gitleaks 가 실패(rc!=0)했는데 리포트가 실행 전과 똑같으면 지난 스캔의
        # 옛 발견 건수다. 이번 결과로 세지 말고 불명(None)으로 드러낸다.
        if rc and stale_stamp == (after.st_mtime_ns, after.st_size):
            raise ValueError("stale gitleaks report")
        report = json.loads(report_path.read_text(encoding="utf-8").strip() or "[]")
        # 목록이 아닌 리포트(dict·문자열 등)의 길이를 발견 건수로 지어내지 않는다.
        r["gitleaks_findings"] = len(report) if isinstance(report, list) else None
    except (OSError, ValueError, TypeError): r["gitleaks_findings"] = None
    r["gitleaks_rc"] = rc
    reqs = [str(x) for x in P.rglob("requirements*.txt") if "node_modules" not in str(x)][:5]
    if reqs or (P / "pyproject.toml").exists():
        vulns = 0; unparsed = 0
        for i, q in enumerate(reqs or [str(P)]):
            arg = f"-r {shlex.quote(q)}" if q.endswith(".txt") else shlex.quote(q)
            # 파일마다 로그를 따로 남긴다 — 예전에는 자릿수(len(str(vulns)))가 같아 서로 덮어썼다.
            rc, _, out = sh(f"pip-audit {arg} -f json --progress-spinner off", log=f"{name}_pip_audit_{i}.log", timeout=600, untrusted=True)
            pa = parse_pip_audit(out); vulns += pa["vulns"]; unparsed += 0 if pa["parsed"] else 1
        r["pip_audit_vulns"] = vulns
        if unparsed: r["pip_audit_unparsed"] = unparsed
    locks = [x for x in P.rglob("package-lock.json") if "node_modules" not in str(x)][:3]
    if locks:
        tot = {}
        for i, l in enumerate(locks):
            rc, _, out = sh("npm audit --json --package-lock-only", cwd=str(l.parent), log=f"{name}_npm_audit_{i}.log", timeout=300, untrusted=True)
            na = parse_npm_audit(out)
            for k, v in na["counts"].items(): tot[k] = tot.get(k, 0) + v
            if not na["parsed"]: tot["unparsed"] = tot.get("unparsed", 0) + 1
        r["npm_audit"] = tot
    dfs = [x for x in P.rglob("Dockerfile") if "node_modules" not in str(x)][:2]
    for i, df in enumerate(dfs):
        rc, s, _ = sh(f"docker build -q -f {shlex.quote(str(df))} -t empire-test-{tag}-{i} {shlex.quote(str(df.parent))}", log=f"{name}_docker_{i}.log", timeout=1500, untrusted=True)
        r.setdefault("docker_build", []).append({"dockerfile": str(df.relative_to(P)), "ok": rc == 0, "secs": s})
    return r
def guarded(check, t):
    """한 타깃의 점검이 예외로 죽어도 나머지 타깃 보고서는 남긴다. 죽은 점검은 crashed 로 표시해 실패로 센다."""
    try: return check(t)
    except Exception as e:  # noqa: BLE001 - 어떤 타깃 오류든 보고서 한 줄로 바꾼다
        return {"target": t, "url": t, "crashed": True, "error": f"{type(e).__name__}: {e}"[:300], "up": 0, "n": 0, "codes": []}
def main():
    md, data = [], []
    for t in TARGETS or ["self"]:
        is_repo = t == "self" or bool(re.match(r"https?://(www\.)?github\.com/[^/]+/[^/#]+/?(#.*)?$", t)) or t.endswith(".git")
        if is_repo:
            r = guarded(repo_scan, t); data.append(r); md += [f"## Repo scan: {t}"] + [f"- {k}: {v}" for k, v in r.items() if k != "target"] + [""]
        else:
            r = guarded(http_check, t); data.append(r)
            md += [f"## HTTP: {t}"] + ([f"- ERROR: {r['error']}"] if r.get("crashed") else []) + [f"- up {r['up']}/{r['n']} codes {' '.join(r['codes'])}",
                   f"- total median {r.get('total_ms_median')} ms, max {r.get('total_ms_max')} ms, TTFB median {r.get('ttfb_ms_median')} ms",
                   tls_line(r) if t.startswith("https") else "- TLS: n/a", ""]
    md.append("Logs/reports (secrets redacted): artifact `logs/`.")
    finish("ops", "보안·인프라부 Security/Infra", md, data)
    bad = any(isinstance(x, dict) and x.get("up") == 0 for x in data)
    raise SystemExit(1 if bad else 0)


if __name__ == "__main__":
    main()

def security_audit_summary(scans):
    """repo_scan 결과 목록 → 보안 감사 요약 dict(순수 함수, 입력 변경 없음).

    gitleaks·pip-audit·npm audit 건수를 합산하되, 파싱 실패(unparsed)와
    gitleaks 결과 불명(None/누락)은 0건으로 숨기지 않고 따로 센다.
    status: 발견·오류·docker 실패가 있으면 "attention", 그게 없고
    불명 항목만 있으면 "unknown", 전부 확인됐고 0건이면 "clean".
    """
    def _count(value):
        return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else 0

    rows = [s for s in scans if isinstance(s, dict)] if isinstance(scans, (list, tuple)) else []
    npm_totals, docker_failures, errors = {}, 0, 0
    gitleaks = pip_vulns = pip_unparsed = npm_unparsed = gitleaks_unknown = 0
    for row in rows:
        if row.get("error"):
            errors += 1
            continue
        if isinstance(row.get("gitleaks_findings"), int) and not isinstance(row.get("gitleaks_findings"), bool):
            gitleaks += _count(row["gitleaks_findings"])
        else:
            gitleaks_unknown += 1
        pip_vulns += _count(row.get("pip_audit_vulns"))
        pip_unparsed += _count(row.get("pip_audit_unparsed"))
        npm = row.get("npm_audit")
        if isinstance(npm, dict):
            for severity, count in npm.items():
                if severity == "unparsed":
                    npm_unparsed += _count(count)
                elif _count(count):
                    npm_totals[str(severity)] = npm_totals.get(str(severity), 0) + _count(count)
        builds = row.get("docker_build")
        if isinstance(builds, (list, tuple)):
            docker_failures += sum(1 for b in builds if isinstance(b, dict) and b.get("ok") is False)
    npm_vulns = sum(npm_totals.values())
    findings = gitleaks + pip_vulns + npm_vulns
    unknown = pip_unparsed + npm_unparsed + gitleaks_unknown
    if findings or errors or docker_failures:
        status = "attention"
    elif unknown or not rows:
        status = "unknown"
    else:
        status = "clean"
    return {"status": status, "scans": len(rows), "errors": errors,
            "gitleaks_findings": gitleaks, "pip_audit_vulns": pip_vulns,
            "npm_audit": npm_totals, "npm_audit_vulns": npm_vulns,
            "docker_failures": docker_failures, "findings_total": findings,
            "unknown": unknown}

def http_health_summary(results):
    """http_check 결과 목록 → 가용성 요약 dict(순수 함수, 입력 변경 없음).

    샘플 수(n) 대비 성공(up) 비율, 전부 실패한 타깃, 가장 느린 중앙값,
    TLS 경고/만료 건수를 모은다. 잘못된 타입·범위 밖 값은 세지 않고,
    샘플이 하나도 없으면 availability_pct=None, status="unknown"으로
    드러내 100% 정상으로 숨기지 않는다.
    """
    def _count(value):
        return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else 0

    def _number(value):
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return None
        return value if math.isfinite(value) else None

    rows = [r for r in results if isinstance(r, dict)] if isinstance(results, (list, tuple)) else []
    samples = up = tls_warn = tls_expired = 0
    down_targets, slowest = [], None
    for row in rows:
        n, row_up = _count(row.get("n")), min(_count(row.get("up")), _count(row.get("n")))
        samples += n
        up += row_up
        if n and row_up == 0:
            down_targets.append(str(row.get("url", "")))
        median = _number(row.get("total_ms_median"))
        if median is not None and (slowest is None or median > slowest["total_ms_median"]):
            slowest = {"url": str(row.get("url", "")), "total_ms_median": median}
        status = row.get("tls_status") or tls_status(row.get("tls_days_left"))
        tls_warn += status == "warn"
        tls_expired += status == "expired"
    if not samples:
        status = "unknown"
    elif up == 0:
        status = "down"
    elif down_targets or up < samples or tls_warn or tls_expired:
        status = "attention"
    else:
        status = "ok"
    return {"status": status, "targets": len(rows), "samples": samples, "up": up,
            "availability_pct": round(up / samples * 100, 1) if samples else None,
            "down_targets": down_targets, "slowest": slowest,
            "tls_warn": tls_warn, "tls_expired": tls_expired}


def http_code_class_summary(codes):
    """http_check codes 목록 → 상태코드 등급별 요약 dict(순수 함수, 입력 변경 없음).

    문자열/정수 코드를 1xx~5xx 로 분류하고, "ERR" 는 error, 그 외
    해석 불가·범위 밖 값은 unknown 으로 따로 센다(조용히 성공으로 숨기지 않음).
    status: 코드가 없으면 "unknown", 2xx/3xx 가 하나도 없으면 "down",
    성공이 있으나 4xx/5xx/error/unknown 이 섞이면 "attention", 전부
    1xx~3xx 이면 "ok".
    """
    rows = list(codes) if isinstance(codes, (list, tuple)) else []
    counts = {"1xx": 0, "2xx": 0, "3xx": 0, "4xx": 0, "5xx": 0, "error": 0, "unknown": 0}
    for code in rows:
        if isinstance(code, str) and code.strip().upper() == "ERR":
            counts["error"] += 1
            continue
        value = None
        if isinstance(code, int) and not isinstance(code, bool):
            value = code
        elif isinstance(code, str) and code.strip().isdigit():
            value = int(code.strip())
        if value is not None and 100 <= value <= 599:
            counts[f"{value // 100}xx"] += 1
        else:
            counts["unknown"] += 1
    total = len(rows)
    up = counts["2xx"] + counts["3xx"]
    problems = counts["4xx"] + counts["5xx"] + counts["error"] + counts["unknown"]
    if not total:
        status = "unknown"
    elif not up:
        status = "down"
    elif problems:
        status = "attention"
    else:
        status = "ok"
    return {"status": status, "total": total, "up": up,
            "up_pct": round(up / total * 100, 1) if total else None, **counts}
