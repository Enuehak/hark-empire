#!/usr/bin/env python3
"""browser_safe_runner.py — ToS-safe Chromium QA runner for the astra-fleet GitHub Actions worker.

Runs the battle-tested ``browser_click_pool.py`` (1 Chromium process + N isolated
BrowserContexts, each with its own cookies / localStorage / cache) behind a strict URL policy.

Modes
-----
* ``selftest`` — synthetic form E2E against the built-in 127.0.0.1 test server only
  (no external network): fill / select / click / DOM verify + cookie/localStorage isolation.
* ``smoke``    — permitted real-site smoke, default ``https://example.com/`` (N contexts).
* ``run``      — tasks JSON (own-site QA / screenshot); every URL must pass the URL policy.
* ``all``      — ``selftest`` then ``smoke`` (default; what the workflow runs).

URL policy (defence in depth: checked statically/DNS before launch AND at request time via a
Playwright route guard on every BrowserContext)
------------------------------------------------------------------------------
* only ``http`` / ``https`` — ``file://``, ``data:``, ``chrome:`` … rejected;
* hostname must be in the explicit allow-list (default: ``example.com``);
* loopback / private / link-local / metadata / CGNAT / ULA / multicast / reserved IPs blocked
  (``ipaddress`` global check, IPv4-mapped IPv6 unwrapped, zone ids stripped);
* every DNS answer must be a public IP (DNS-rebinding answers are rejected);
* userinfo (``user:pass@host``), IP-literal hosts, numeric-only hostnames, ``localhost`` and
  ``*.local`` / ``*.internal`` / ``*.home.arpa`` … are rejected.

The only non-public origin ever allowed is the random-port 127.0.0.1 test server spawned
inside ``selftest`` (never exposed to ``smoke`` / ``run``).

No secrets are read, printed or written. Writes a JSON summary (``--out``) suitable for
``actions/upload-artifact``.
"""
from __future__ import annotations

import argparse
import io
import ipaddress
import json
import os
import re
import socket
import sys
import time
from urllib.parse import urlsplit

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import browser_click_pool as bcp  # noqa: E402

VERSION = "1.0.0"
DEFAULT_ALLOW_HOSTS = ("example.com",)
MAX_WORKERS = 16
_ALLOWED_SCHEMES = ("http", "https")
_BLOCKED_HOSTNAMES = frozenset({
    "localhost", "localhost.localdomain", "ip6-localhost", "ip6-loopback",
    "metadata", "metadata.google.internal", "metadata.goog", "instance-data",
    "host.docker.internal", "gateway.docker.internal", "kubernetes.default.svc",
})
_BLOCKED_HOST_SUFFIXES = (
    ".localhost", ".local", ".localdomain", ".internal", ".home.arpa",
    ".lan", ".svc", ".cluster.local",
)
_HOSTNAME_RE = re.compile(
    r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+$"
)
_ALLOWED_ACTIONS = frozenset({
    "goto", "fill", "type", "press", "select", "check", "uncheck", "click",
    "wait_for", "wait_ms", "expect_text", "expect_value", "expect_js", "eval", "screenshot",
})

# Runtime policy for the request-time route guard (set in main()).
_POLICY = {"allow_hosts": tuple(DEFAULT_ALLOW_HOSTS), "local_origin": None}


# --------------------------------------------------------------------------- #
# URL policy
# --------------------------------------------------------------------------- #
def parse_allow_hosts(raw):
    """Parse a comma separated allow-list → sorted list of lowercase hostnames.

    ``example.com`` is always included (the official permitted smoke target). Wildcards,
    schemes, paths, ports, IP literals and private/internal names raise ``ValueError``.
    """
    if raw is None:
        items = []
    elif isinstance(raw, (list, tuple, set)):
        items = [str(x) for x in raw]
    else:
        items = str(raw).split(",")
    out = []
    for it in items:
        h = it.strip().lower().rstrip(".")
        if not h:
            continue
        if h == "*" or any(c in h for c in "*/:@ ?#"):
            raise ValueError("invalid allow host: %r" % (it,))
        ip_literal = False
        try:
            ipaddress.ip_address(h)
            ip_literal = True
        except ValueError:
            pass
        if ip_literal:
            raise ValueError("IP literal not allowed in allow host: %r" % (it,))
        if not _HOSTNAME_RE.match(h):
            raise ValueError("invalid allow host: %r" % (it,))
        if h in _BLOCKED_HOSTNAMES or h.endswith(_BLOCKED_HOST_SUFFIXES):
            raise ValueError("blocked allow host: %r" % (it,))
        out.append(h)
    for d in DEFAULT_ALLOW_HOSTS:
        if d not in out:
            out.append(d)
    return sorted(set(out))


def ip_is_public(addr):
    """True only for globally routable unicast public IPs; everything else is SSRF-blocked."""
    try:
        ip = ipaddress.ip_address(str(addr).split("%", 1)[0])
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    if (ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast
            or ip.is_reserved or ip.is_unspecified):
        return False
    try:
        return bool(ip.is_global)
    except Exception:  # noqa: BLE001
        return False


def host_in_allowlist(host, allow_hosts):
    host = str(host or "").lower().rstrip(".")
    for a in allow_hosts or ():
        a = str(a).lower().rstrip(".")
        if a and (host == a or host.endswith("." + a)):
            return True
    return False


def validate_url(url, allow_hosts, *, resolve=True, resolver=None):
    """Apply the full URL policy. Returns ``(ok, reason)``."""
    if not isinstance(url, str) or not url.strip():
        return False, "empty_url"
    raw = url.strip()
    if len(raw) > 2048:
        return False, "url_too_long"
    try:
        parts = urlsplit(raw)
    except ValueError:
        return False, "bad_url"
    scheme = (parts.scheme or "").lower()
    if scheme not in _ALLOWED_SCHEMES:
        return False, "blocked_scheme:%s" % (scheme or "none")
    if parts.username is not None or parts.password is not None:
        return False, "userinfo_not_allowed"
    host = (parts.hostname or "").strip().lower().rstrip(".")
    if not host:
        return False, "empty_host"
    if host in _BLOCKED_HOSTNAMES or host.endswith(_BLOCKED_HOST_SUFFIXES):
        return False, "blocked_host:%s" % host
    ip_literal = False
    try:
        ipaddress.ip_address(host)
        ip_literal = True
    except ValueError:
        pass
    if ip_literal:
        return False, "blocked_ip_literal:%s" % host
    if host.replace(".", "").isdigit():
        return False, "blocked_numeric_host:%s" % host
    if not _HOSTNAME_RE.match(host):
        return False, "bad_hostname:%s" % host
    if not host_in_allowlist(host, allow_hosts):
        return False, "host_not_allowed:%s" % host
    try:
        port = parts.port
    except ValueError:
        return False, "bad_port"
    if port is not None and not (1 <= port <= 65535):
        return False, "bad_port"
    if not resolve:
        return True, None
    try:
        fn = resolver or socket.getaddrinfo
        infos = fn(host, port or (443 if scheme == "https" else 80), type=socket.SOCK_STREAM)
    except Exception as e:  # noqa: BLE001
        return False, "dns_failed:%s" % type(e).__name__
    ips = []
    for info in infos or []:
        try:
            ips.append(str(info[4][0]))
        except Exception:  # noqa: BLE001
            continue
    if not ips:
        return False, "dns_empty"
    for ip in ips:
        if not ip_is_public(ip):
            return False, "blocked_ip:%s" % ip
    return True, None


def validate_tasks(tasks, allow_hosts, *, resolve=True, resolver=None):
    """Validate a browser_click_pool tasks list. Returns ``(ok, errors)``."""
    errors = []
    if not isinstance(tasks, list):
        return False, ["tasks_not_a_list"]
    if len(tasks) > 200:
        return False, ["too_many_tasks:%d>200" % len(tasks)]
    for i, t in enumerate(tasks):
        if not isinstance(t, dict):
            errors.append("task[%d]:not_an_object" % i)
            continue
        targets = []
        if t.get("url"):
            targets.append(("task[%d].url" % i, t.get("url")))
        steps = t.get("steps") or []
        if not isinstance(steps, list):
            errors.append("task[%d].steps:not_a_list" % i)
            continue
        if len(steps) > 100:
            errors.append("task[%d]:too_many_steps:%d>100" % (i, len(steps)))
            continue
        for j, step in enumerate(steps):
            if not isinstance(step, dict):
                errors.append("task[%d].steps[%d]:not_an_object" % (i, j))
                continue
            act = step.get("action")
            if act not in _ALLOWED_ACTIONS:
                errors.append("task[%d].steps[%d]:action_not_allowed:%s" % (i, j, act))
                continue
            if act == "goto":
                if not step.get("url"):
                    errors.append("task[%d].steps[%d]:goto_url_missing" % (i, j))
                else:
                    targets.append(("task[%d].steps[%d].goto" % (i, j), step["url"]))
            if act == "screenshot":
                p = str(step.get("path") or "")
                if not p or os.path.isabs(p) or ".." in p.split("/"):
                    errors.append("task[%d].steps[%d]:screenshot_path_invalid" % (i, j))
        if not targets:
            errors.append("task[%d]:no_url" % i)
        for label, u in targets:
            ok, why = validate_url(u, allow_hosts, resolve=resolve, resolver=resolver)
            if not ok:
                errors.append("%s:%s" % (label, why))
    return (len(errors) == 0), errors


# --------------------------------------------------------------------------- #
# Request-time guard inside every BrowserContext
# --------------------------------------------------------------------------- #
def _runtime_url_allowed(url):
    try:
        parts = urlsplit(str(url))
    except ValueError:
        return False
    scheme = (parts.scheme or "").lower()
    if scheme not in _ALLOWED_SCHEMES:
        return False
    host = (parts.hostname or "").lower().rstrip(".")
    try:
        port = parts.port or (443 if scheme == "https" else 80)
    except ValueError:
        return False
    lo = _POLICY.get("local_origin")
    if lo and host == lo[0] and port == lo[1]:
        return True  # selftest built-in loopback test server (per-run random port)
    ok, _why = validate_url(url, _POLICY["allow_hosts"], resolve=False)
    return ok


class GuardedBrowserClickPool(bcp.BrowserClickPool):
    """browser_click_pool.BrowserClickPool + per-request allow-list guard on every context."""

    async def new_context(self):
        ctx = await super().new_context()  # registers the block-media route (if enabled)

        async def _guard(route):
            try:
                if _runtime_url_allowed(route.request.url):
                    await route.fallback()  # → next handler: media blocker / continue
                else:
                    await route.abort("blockedbyclient")
            except Exception:  # noqa: BLE001
                try:
                    await route.abort("failed")
                except Exception:  # noqa: BLE001
                    pass

        # Playwright runs routes in reverse registration order: _guard first, then the media blocker.
        await ctx.route("**/*", _guard)
        return ctx


# --------------------------------------------------------------------------- #
# Running browser_click_pool modes behind the guard
# --------------------------------------------------------------------------- #
def _run_bcp(argv_tail, out_path):
    """Invoke browser_click_pool.main(argv) and return (rc, report, stdout_text)."""
    argv = list(argv_tail) + ["--out", out_path]
    buf = io.StringIO()
    old = sys.stdout
    sys.stdout = buf
    try:
        rc = bcp.main(argv)
    finally:
        sys.stdout = old
    report = None
    try:
        with open(out_path, "r", encoding="utf-8") as f:
            report = json.load(f)
    except Exception:  # noqa: BLE001
        report = None
    return rc, report, buf.getvalue()


def _common_worker_args(args):
    out = ["--workers", str(args.workers), "--min-avail-mb", str(args.min_avail_mb),
           "--timeout-ms", str(args.timeout_ms), "--locale", args.locale]
    if args.no_hold:
        out.append("--no-hold")
    else:
        out += ["--hold-seconds", str(args.hold_seconds)]
    return out


def build_parser():
    ap = argparse.ArgumentParser(
        description="ToS-safe Chromium QA runner (browser_click_pool + URL policy)")
    ap.add_argument("--version", action="version", version="browser_safe_runner " + VERSION)
    ap.add_argument("--mode", choices=("all", "selftest", "smoke", "run"), default="all")
    ap.add_argument("--node", default=os.environ.get("FLEET_NODE") or socket.gethostname())
    ap.add_argument("--workers", type=int, default=8,
                    help="concurrent isolated BrowserContexts (1-%d, default 8)" % MAX_WORKERS)
    ap.add_argument("--min-avail-mb", type=int, default=2048,
                    help="memory guard: refuse to start/allocate below this MemAvailable (default 2048)")
    ap.add_argument("--allow-hosts", default=os.environ.get("BROWSER_ALLOW_HOSTS", "example.com"),
                    help="comma separated public hosts allowed besides example.com (default example.com)")
    ap.add_argument("--url", default="https://example.com/",
                    help="smoke target (must pass the URL policy)")
    ap.add_argument("--expect", default="Example Domain", help="smoke: expected document.title")
    ap.add_argument("--tasks", default=None, help="tasks JSON for --mode run")
    ap.add_argument("--out", default=None, help="summary JSON path")
    ap.add_argument("--report-dir", default=None,
                    help="directory for raw selftest/smoke/run reports (default: next to --out)")
    ap.add_argument("--timeout-ms", type=int, default=30000)
    ap.add_argument("--hold-seconds", type=float, default=1.5)
    ap.add_argument("--no-hold", action="store_true")
    ap.add_argument("--locale", default="ko-KR")
    ap.add_argument("--seed", type=int, default=20261223)
    return ap


def main(argv=None):
    args = build_parser().parse_args(argv)
    t0 = time.time()

    if not (1 <= args.workers <= MAX_WORKERS):
        print(json.dumps({"ok": False, "error": "workers must be 1..%d (got %s)" % (MAX_WORKERS, args.workers)}))
        return 2
    if args.min_avail_mb < 512:
        print(json.dumps({"ok": False, "error": "min_avail_mb must be >= 512"}))
        return 2
    try:
        allow_hosts = parse_allow_hosts(args.allow_hosts)
    except ValueError as e:
        print(json.dumps({"ok": False, "error": "bad_allow_hosts: %s" % e}))
        return 2

    out_path = args.out or os.path.join(os.environ.get("RUNNER_TEMP", "/tmp"), "browser_summary.json")
    report_dir = args.report_dir or os.path.dirname(os.path.abspath(out_path)) or "."
    os.makedirs(report_dir, exist_ok=True)

    _POLICY["allow_hosts"] = tuple(allow_hosts)
    _POLICY["local_origin"] = None
    bcp.BrowserClickPool = GuardedBrowserClickPool  # every pool instance gets the route guard

    pwinfo = bcp._playwright_info()
    summary = {
        "tool": "browser_safe_runner", "version": VERSION,
        "ts": time.strftime("%Y-%m-%d %H:%M:%S %Z"),
        "node": args.node, "github_run_id": os.environ.get("GITHUB_RUN_ID") or None,
        "mode": args.mode, "workers": args.workers, "min_avail_mb": args.min_avail_mb,
        "allow_hosts": allow_hosts,
        "url_policy": {
            "allowed_schemes": list(_ALLOWED_SCHEMES),
            "allow_hosts": allow_hosts,
            "ssrf_blocked": True,
            "blocked": ["loopback", "private", "link-local/metadata", "CGNAT", "ULA",
                        "multicast", "reserved", "file://", "userinfo", "ip-literal",
                        "numeric-host", "non-allowlisted-host", "private-dns-answer"],
        },
        "host": {
            "cpu_cores": os.cpu_count(),
            "mem_total_mb": bcp.mem_total_mb(),
            "mem_avail_mb": bcp.mem_avail_mb(),
            "playwright_installed": pwinfo.get("playwright_installed"),
            "playwright_version": pwinfo.get("version"),
            "chromium_bin_count": len(pwinfo.get("chromium_bins") or []),
        },
    }

    checks = {}
    overall_ok = True
    reports = {}

    def _selftest():
        nonlocal overall_ok
        orig_start = bcp.start_test_server

        def _start_wrapped():
            srv, base = orig_start()
            try:
                p = urlsplit(base)
                _POLICY["local_origin"] = ((p.hostname or "127.0.0.1").lower(), int(p.port or 80))
            except Exception:  # noqa: BLE001
                _POLICY["local_origin"] = None
            return srv, base

        bcp.start_test_server = _start_wrapped
        try:
            out = os.path.join(report_dir, "selftest_report.json")
            argv_ = ["selftest"] + _common_worker_args(args) + ["--seed", str(args.seed)]
            rc, rep, _ = _run_bcp(argv_, out)
        finally:
            bcp.start_test_server = orig_start
            _POLICY["local_origin"] = None
        reports["selftest"] = rep
        iso = (rep or {}).get("isolation") or {}
        total = (rep or {}).get("tasks_total")
        okn = (rep or {}).get("tasks_ok")
        checks["selftest_rc"] = rc
        checks["selftest_ok"] = bool(rep and rep.get("ok"))
        checks["selftest_all_pass"] = bool(total and okn == total and total == args.workers)
        checks["isolation_ok"] = bool(iso.get("isolated") and iso.get("contexts_total") == args.workers
                                       and iso.get("contexts_verified_isolated") == args.workers)
        if not (checks["selftest_ok"] and checks["selftest_all_pass"] and checks["isolation_ok"]):
            overall_ok = False

    def _smoke():
        nonlocal overall_ok
        checks["smoke_url"] = args.url
        ok, why = validate_url(args.url, allow_hosts, resolve=True)
        checks["smoke_url_allowed"] = ok
        if not ok:
            checks["smoke_url_reason"] = why
            reports["smoke"] = {"ok": False, "error": "url_policy:" + why, "url": args.url}
            overall_ok = False
            return
        out = os.path.join(report_dir, "smoke_report.json")
        argv_ = ["smoke", "--url", args.url, "--expect", args.expect] + _common_worker_args(args)
        rc, rep, _ = _run_bcp(argv_, out)
        reports["smoke"] = rep
        checks["smoke_rc"] = rc
        checks["smoke_ok"] = bool(rep and rep.get("ok"))
        if not checks["smoke_ok"]:
            overall_ok = False

    def _run_tasks():
        nonlocal overall_ok
        if not args.tasks:
            checks["run_ok"] = False
            checks["run_error"] = "tasks_required"
            overall_ok = False
            return
        try:
            with open(args.tasks, "r", encoding="utf-8") as f:
                tasks = json.load(f)
        except Exception as e:  # noqa: BLE001
            checks["run_ok"] = False
            checks["run_error"] = "tasks_unreadable:%s" % type(e).__name__
            overall_ok = False
            return
        ok, errs = validate_tasks(tasks, allow_hosts, resolve=True)
        checks["tasks_policy_ok"] = ok
        if not ok:
            checks["tasks_policy_errors"] = errs[:20]
            reports["run"] = {"ok": False, "error": "url_policy", "errors": errs[:20]}
            overall_ok = False
            return
        out = os.path.join(report_dir, "run_report.json")
        argv_ = ["run", "--tasks", args.tasks] + _common_worker_args(args)
        rc, rep, _ = _run_bcp(argv_, out)
        reports["run"] = rep
        checks["run_rc"] = rc
        checks["run_ok"] = bool(rep and rep.get("ok"))
        if not checks["run_ok"]:
            overall_ok = False

    if args.mode in ("all", "selftest"):
        _selftest()
    if args.mode in ("all", "smoke"):
        _smoke()
    if args.mode == "run":
        _run_tasks()

    summary["ok"] = bool(overall_ok)
    summary["checks"] = checks
    summary["elapsed_seconds"] = round(time.time() - t0, 2)
    for k, v in reports.items():
        if v is not None:
            summary[k] = v

    try:
        with open(out_path, "w", encoding="utf-8") as f:
            json.dump(summary, f, ensure_ascii=False, indent=2)
    except OSError as e:
        print(json.dumps({"ok": False, "error": "summary_write_failed:%s" % type(e).__name__}))

    line = json.dumps({"ok": summary["ok"], "mode": args.mode, "workers": args.workers,
                       "checks": checks, "elapsed_seconds": summary["elapsed_seconds"]},
                      ensure_ascii=False)
    print(line)

    step_summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if step_summary:
        try:
            st = (reports.get("selftest") or {})
            sm = (reports.get("smoke") or {})
            md = ["### 🌐 Safe Chromium QA — `%s` (workers=%d)" % (args.node, args.workers), ""]
            if st:
                md.append("- selftest: ok=**%s** %s/%s ok · isolation %s/%s · wall %ss" % (
                    st.get("ok"), st.get("tasks_ok"), st.get("tasks_total"),
                    (st.get("isolation") or {}).get("contexts_verified_isolated"),
                    (st.get("isolation") or {}).get("contexts_total"),
                    st.get("wall_total_seconds")))
            if sm:
                md.append("- smoke `%s`: ok=**%s** %s/%s · wall %ss" % (
                    args.url, sm.get("ok"), sm.get("tasks_ok"), sm.get("tasks_total"),
                    sm.get("wall_total_seconds")))
            md.append("- URL policy: allow_hosts=%s · SSRF/file:// blocked · `%s`" % (
                ",".join(allow_hosts), "PASS" if overall_ok else "FAIL"))
            with open(step_summary, "a", encoding="utf-8") as f:
                f.write("\n".join(md) + "\n")
        except OSError:
            pass

    return 0 if overall_ok else 1


if __name__ == "__main__":
    sys.exit(main())
