#!/usr/bin/env python3
"""
browser_click_pool.py — Lightweight concurrent browser click/input worker pool.

Design
------
* ONE Chromium process per node (`playwright.chromium.launch`) shared by N isolated
  `BrowserContext`s.  Each task gets its own fresh context (own cookies, localStorage,
  cache) so N click/input jobs run concurrently without paying N x full browser footprint.
* Chromium flags tuned for small cloud nodes:
    --disable-dev-shm-usage  (tiny /dev/shm)
    --no-sandbox             (running as root / inside container nodes)
    --disable-gpu / --mute-audio / background throttling off
* Optional media blocking (`--block-media`, default ON): image / media / font requests are
  aborted via a context route -> saves bandwidth + RAM, DOM/click/input unaffected.
* Memory guard: before launching and before every new context the pool reads
  /proc/meminfo MemAvailable and refuses to run below `--min-avail-mb`
  (recommended: jakebot 4096 MB, Hoody nodes 512 MB).
* Resource sampling: a background thread samples MemAvailable, Chromium process-tree RSS
  and CPU (node-wide + Chromium per-PID jiffies) every 0.1 s for the stress report.

Commands
--------
  info     Show host resources, Playwright/Chromium presence, recommended worker count.
  selftest Local E2E stress: built-in HTML form server -> N concurrent contexts each
           fill + click + verify DOM + cookie/localStorage isolation + page navigation.
  smoke    Real-site smoke (e.g. https://example.com/) with N concurrent contexts.
  run      Run tasks from a JSON file: [{"url": ..., "steps": [...]}, ...]

Every command prints a JSON report (and writes --out path if given).

Step actions (run/selftest/smoke):
  goto {url, wait_until?, timeout_ms?}, fill {selector, value}, type {selector, text, delay?},
  press {selector, key}, select {selector, value}, check {selector}, uncheck {selector},
  click {selector}, wait_for {selector, state?}, wait_ms {ms},
  expect_text {selector, equals|contains}, expect_value {selector, equals|contains},
  expect_js {expr, equals|contains}, eval {expr, as?}, screenshot {path}
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import random
import socket
import statistics
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

try:
    from playwright.async_api import async_playwright
except Exception:  # pragma: no cover - reported at runtime
    async_playwright = None

VERSION = "1.0.0"
PAGE_KB = os.sysconf("SC_PAGE_SIZE") // 1024
CLK_TCK = os.sysconf("SC_CLK_TCK")

BLOCK_TYPES = {"image", "media", "font"}

CHROMIUM_BASE_ARGS = [
    "--disable-dev-shm-usage",
    "--no-sandbox",
    "--disable-gpu",
    "--mute-audio",
    "--no-first-run",
    "--disable-extensions",
    "--disable-default-apps",
    "--disable-background-timer-throttling",
    "--disable-backgrounding-occluded-windows",
    "--disable-renderer-backgrounding",
    "--disable-features=Translate,BackForwardCache,AcceptCHFrame,MediaRouter",
    "--metrics-recording-only",
]

_CHROMIUM_COMM = {
    "chrome", "chromium", "chromium-browser", "headless_shell",
    "chrome-headless-shell", "chrome_crashpad_handler",
}


class MemoryGuardError(RuntimeError):
    pass


# --------------------------------------------------------------------------- #
# /proc helpers
# --------------------------------------------------------------------------- #
def _meminfo() -> dict:
    info = {}
    with open("/proc/meminfo", "r", encoding="ascii", errors="replace") as f:
        for line in f:
            k, v = line.split(":", 1)
            info[k.strip()] = int(v.strip().split()[0])
    return info


def mem_avail_mb() -> int:
    try:
        return _meminfo().get("MemAvailable", 0) // 1024
    except Exception:
        return 0


def mem_total_mb() -> int:
    try:
        return _meminfo().get("MemTotal", 0) // 1024
    except Exception:
        return 0


def _read_proc_stat():
    try:
        with open("/proc/stat", "r", encoding="ascii", errors="replace") as f:
            parts = f.readline().split()
        vals = [int(x) for x in parts[1:9]]  # user..steal (8 fields)
        total = sum(vals)
        idle = vals[3] + vals[4]  # idle + iowait
        return total, idle
    except Exception:
        return 0, 0


def chromium_procs() -> dict:
    """Return {pid: {"rss_kb": int, "cpu_jiffies": int, "comm": str}} for Chromium processes."""
    out = {}
    try:
        pids = [int(x) for x in os.listdir("/proc") if x.isdigit()]
    except Exception:
        return out
    for pid in pids:
        try:
            with open(f"/proc/{pid}/stat", "r", encoding="utf-8", errors="replace") as f:
                stat = f.read()
            l = stat.find("(")
            r = stat.rfind(")")
            comm = stat[l + 1:r]
            rest = stat[r + 2:].split()
            utime = int(rest[11])
            stime = int(rest[12])
            with open(f"/proc/{pid}/statm", "r", encoding="ascii", errors="replace") as f:
                statm = f.read().split()
            rss_pages = int(statm[1])
            try:
                exe = os.readlink(f"/proc/{pid}/exe")
            except Exception:
                exe = ""
            try:
                with open(f"/proc/{pid}/cmdline", "rb") as f:
                    cmd = f.read().replace(b"\0", b" ").decode("utf-8", "replace")
            except Exception:
                cmd = ""
            if not ("ms-playwright" in exe or "ms-playwright" in cmd or
                    comm in _CHROMIUM_COMM or "headless_shell" in cmd or "chrome-linux" in cmd):
                continue
            out[pid] = {"rss_kb": rss_pages * PAGE_KB, "cpu_jiffies": utime + stime, "comm": comm}
        except Exception:
            continue
    return out


class ResourceSampler(threading.Thread):
    """Samples MemAvailable, Chromium RSS and CPU in the background."""

    def __init__(self, interval=0.1):
        super().__init__(daemon=True)
        self.interval = interval
        self._stop = threading.Event()
        self.lock = threading.Lock()
        self.samples = []
        self.chromium_cpu_s = 0.0
        self._pid_prev = {}
        self._cpu_prev = None  # (total, idle, t)
        self.node_cpu_pcts = []
        self.run_cpu_busy_jiffies = 0
        self.run_cpu_total_jiffies = 0
        self.sample()

    def sample(self):
        avail = mem_avail_mb()
        procs = chromium_procs()
        rss_kb = sum(p["rss_kb"] for p in procs.values())
        for pid, p in procs.items():
            prev = self._pid_prev.get(pid, 0)
            cur = p["cpu_jiffies"]
            if cur > prev:
                self.chromium_cpu_s += (cur - prev) / CLK_TCK
            self._pid_prev[pid] = cur
        alive = set(procs)
        for pid in list(self._pid_prev):
            if pid not in alive:
                del self._pid_prev[pid]
        total, idle = _read_proc_stat()
        now = time.monotonic()
        pct = None
        if self._cpu_prev is not None:
            dt, di, t0 = self._cpu_prev
            dtotal = total - dt
            didle = idle - di
            if dtotal > 0:
                self.run_cpu_busy_jiffies += max(0, dtotal - didle)
                self.run_cpu_total_jiffies += dtotal
                pct = round(100.0 * (dtotal - didle) / dtotal, 2)
                self.node_cpu_pcts.append(pct)
            del t0
        self._cpu_prev = (total, idle, now)
        s = {
            "t": round(time.monotonic(), 3),
            "avail_mb": avail,
            "chromium_rss_mb": round(rss_kb / 1024.0, 1),
            "chromium_procs": len(procs),
            "cpu_pct": pct,
        }
        with self.lock:
            self.samples.append(s)

    def run(self):
        while not self._stop.wait(self.interval):
            self.sample()

    def stop(self):
        self._stop.set()

    # ---- aggregation ----
    def summary(self):
        with self.lock:
            samples = list(self.samples)
        if not samples:
            return {}
        rss = [s["chromium_rss_mb"] for s in samples]
        avail = [s["avail_mb"] for s in samples]
        procs = [s["chromium_procs"] for s in samples]
        cpu = self.node_cpu_pcts or [0.0]
        return {
            "samples": len(samples),
            "chromium_rss_peak_mb": max(rss),
            "chromium_rss_last_mb": rss[-1],
            "chromium_procs_peak": max(procs),
            "avail_min_mb": min(avail),
            "avail_last_mb": avail[-1],
            "node_cpu_avg_pct": round(statistics.mean(cpu), 2),
            "node_cpu_peak_pct": max(cpu),
            "chromium_cpu_seconds": round(self.chromium_cpu_s, 2),
        }


# --------------------------------------------------------------------------- #
# Pool
# --------------------------------------------------------------------------- #
async def _block_route(route):
    try:
        if route.request.resource_type in BLOCK_TYPES:
            await route.abort()
        else:
            await route.continue_()
    except Exception:
        pass


async def run_steps(page, task, default_timeout_ms=30000):
    """Execute a task's steps on a page; returns collected outputs."""
    t0 = time.perf_counter()
    steps = list(task.get("steps") or [])
    if task.get("url") and (not steps or steps[0].get("action") != "goto"):
        steps.insert(0, {"action": "goto", "url": task["url"]})
    outputs = {}
    for i, step in enumerate(steps):
        act = step.get("action")
        timeout = step.get("timeout_ms", default_timeout_ms)
        if act == "goto":
            resp = await page.goto(step["url"], wait_until=step.get("wait_until", "domcontentloaded"), timeout=timeout)
            outputs[f"goto_status_{i}"] = resp.status if resp is not None else None
        elif act == "fill":
            await page.fill(step["selector"], str(step["value"]), timeout=timeout)
        elif act == "type":
            await page.type(step["selector"], str(step["text"]), delay=int(step.get("delay", 5)), timeout=timeout)
        elif act == "click":
            await page.click(step["selector"], timeout=timeout)
        elif act == "press":
            await page.press(step["selector"], step["key"], timeout=timeout)
        elif act == "select":
            await page.select_option(step["selector"], str(step["value"]), timeout=timeout)
        elif act == "check":
            await page.check(step["selector"], timeout=timeout)
        elif act == "uncheck":
            await page.uncheck(step["selector"], timeout=timeout)
        elif act == "wait_for":
            await page.wait_for_selector(step["selector"], state=step.get("state", "visible"), timeout=timeout)
        elif act == "wait_ms":
            await page.wait_for_timeout(int(step.get("ms", 100)))
        elif act == "expect_text":
            got = ((await page.text_content(step["selector"], timeout=timeout)) or "").strip()
            exp = step.get("equals")
            if exp is not None and got != str(exp):
                raise AssertionError(f"expect_text {step['selector']}: got {got!r} != {exp!r}")
            if "contains" in step and str(step["contains"]) not in got:
                raise AssertionError(f"expect_text {step['selector']}: {step['contains']!r} not in {got!r}")
            outputs[f"text_{i}"] = got
        elif act == "expect_value":
            got = await page.input_value(step["selector"], timeout=timeout)
            exp = step.get("equals")
            if exp is not None and got != str(exp):
                raise AssertionError(f"expect_value {step['selector']}: got {got!r} != {exp!r}")
            if "contains" in step and str(step["contains"]) not in got:
                raise AssertionError(f"expect_value {step['selector']}: {step['contains']!r} not in {got!r}")
            outputs[f"value_{i}"] = got
        elif act == "expect_js":
            got = await page.evaluate(step["expr"])
            exp = step.get("equals")
            if exp is not None and got != exp:
                raise AssertionError(f"expect_js {step['expr']}: got {got!r} != {exp!r}")
            if "contains" in step and (got is None or str(step["contains"]) not in str(got)):
                raise AssertionError(f"expect_js {step['expr']}: {step['contains']!r} not in {got!r}")
            outputs[f"js_{i}"] = got
        elif act == "eval":
            outputs[step.get("as", f"eval_{i}")] = await page.evaluate(step["expr"])
        elif act == "screenshot":
            await page.screenshot(path=step["path"], full_page=bool(step.get("full_page", False)))
        else:
            raise ValueError(f"unknown step action: {act!r}")
    outputs["steps_ms"] = round((time.perf_counter() - t0) * 1000, 1)
    return outputs


class BrowserClickPool:
    """1 Chromium process + N isolated BrowserContexts."""

    def __init__(self, workers=8, *, block_media=True, min_avail_mb=512, headless=True,
                 timeout_ms=30000, viewport=None, locale="ko-KR", extra_args=None,
                 slow_mo=0):
        self.workers = max(1, int(workers))
        self.block_media = block_media
        self.min_avail_mb = int(min_avail_mb)
        self.headless = headless
        self.timeout_ms = int(timeout_ms)
        self.viewport = viewport or {"width": 1280, "height": 720}
        self.locale = locale
        self.extra_args = list(extra_args or [])
        self.slow_mo = slow_mo
        self._pw = None
        self._browser = None

    async def start(self):
        if async_playwright is None:
            raise RuntimeError("playwright is not installed (pip install playwright && playwright install chromium)")
        avail = mem_avail_mb()
        if avail < self.min_avail_mb:
            raise MemoryGuardError(f"memory_guard: MemAvailable {avail} MB < min_avail_mb {self.min_avail_mb} MB")
        self._pw = await async_playwright().start()
        self._browser = await self._pw.chromium.launch(
            headless=self.headless,
            args=CHROMIUM_BASE_ARGS + self.extra_args,
            slow_mo=self.slow_mo,
        )
        return self

    async def new_context(self):
        ctx = await self._browser.new_context(
            viewport=self.viewport, locale=self.locale, ignore_https_errors=True,
        )
        ctx.set_default_timeout(self.timeout_ms)
        if self.block_media:
            await ctx.route("**/*", _block_route)
        return ctx

    async def run(self, tasks, *, hold_until_all_done=False, hold_seconds=0.0):
        """Run tasks concurrently (max `workers` at a time), one fresh context per task.

        With hold_until_all_done=True (only when len(tasks) <= workers) every context stays
        open until all tasks finish + hold_seconds so peak memory is measured realistically.
        """
        n = len(tasks)
        results = [None] * n
        sem = asyncio.Semaphore(self.workers)
        hold = bool(hold_until_all_done and n <= self.workers and n > 0)
        release = asyncio.Event()
        lock = asyncio.Lock()
        finished = 0

        async def _release_barrier():
            nonlocal finished
            if not hold:
                return
            async with lock:
                finished += 1
                if finished >= n:
                    release.set()
            await release.wait()
            if hold_seconds:
                await asyncio.sleep(hold_seconds)

        async def _one(idx, task):
            async with sem:
                t0 = time.perf_counter()
                if mem_avail_mb() < self.min_avail_mb:
                    results[idx] = {
                        "idx": idx, "ok": False, "elapsed_ms": 0.0,
                        "error": f"memory_guard: avail {mem_avail_mb()}MB < {self.min_avail_mb}MB",
                    }
                    await _release_barrier()
                    return
                ctx = None
                try:
                    ctx = await self.new_context()
                    avail_now = mem_avail_mb()
                    if avail_now < self.min_avail_mb:
                        raise MemoryGuardError(
                            f"memory_guard: avail {avail_now}MB < {self.min_avail_mb}MB after opening context"
                        )
                    page = await ctx.new_page()
                    outs = await run_steps(page, task, self.timeout_ms)
                    results[idx] = {
                        "idx": idx, "ok": True,
                        "elapsed_ms": round((time.perf_counter() - t0) * 1000, 1),
                        "outputs": outs,
                    }
                except Exception as e:  # noqa: BLE001
                    results[idx] = {
                        "idx": idx, "ok": False,
                        "elapsed_ms": round((time.perf_counter() - t0) * 1000, 1),
                        "error": f"{type(e).__name__}: {str(e)[:400]}",
                    }
                finally:
                    await _release_barrier()
                    if ctx is not None:
                        try:
                            await ctx.close()
                        except Exception:
                            pass

        await asyncio.gather(*[_one(i, t) for i, t in enumerate(tasks)])
        return results

    async def close(self):
        try:
            if self._browser is not None:
                await self._browser.close()
        finally:
            if self._pw is not None:
                try:
                    await self._pw.stop()
                except Exception:
                    pass
            self._browser = None
            self._pw = None


# --------------------------------------------------------------------------- #
# Built-in local test form server (no external network needed)
# --------------------------------------------------------------------------- #
TEST_HTML = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>Click Pool Test Form</title>
<style>body{font-family:sans-serif;margin:24px} input,select,button{font-size:16px;margin:4px}</style>
</head><body>
<h1 id="h1">Click Pool Test</h1>
<form id="f" onsubmit="return false">
  <input id="name" name="name" placeholder="name" autocomplete="off">
  <input id="email" name="email" placeholder="email" autocomplete="off">
  <select id="color" name="color">
    <option value="red">Red</option><option value="blue">Blue</option><option value="green">Green</option>
  </select>
  <button id="go" type="button">Submit</button>
</form>
<div id="result">idle</div>
<div id="count" data-count="0">0</div>
<a id="to-page2" href="/page2">Go to page 2</a>
<script>
var go = document.getElementById('go');
go.addEventListener('click', function () {
  var name = document.getElementById('name').value.trim();
  var email = document.getElementById('email').value.trim();
  var color = document.getElementById('color').value;
  var result = document.getElementById('result');
  if (!name) { result.textContent = 'error:empty'; return; }
  localStorage.setItem('lastName', name);
  localStorage.setItem('lastEmail', email);
  document.cookie = 'pool_token=' + encodeURIComponent(name) + '; path=/';
  result.textContent = 'submitted:' + name + ':' + email + ':' + color;
  var c = document.getElementById('count');
  c.dataset.count = String((+c.dataset.count) + 1);
  c.textContent = c.dataset.count;
});
</script>
</body></html>"""

PAGE2_HTML = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>Click Pool Page 2</title></head>
<body>
<h1 id="p2h1">Page 2</h1>
<div id="p2storage"></div>
<script>
document.getElementById('p2storage').textContent = localStorage.getItem('lastName') || 'none';
</script>
</body></html>"""


class _TestHandler(BaseHTTPRequestHandler):
    def log_message(self, *args):  # silence
        pass

    def do_GET(self):  # noqa: N802
        path = self.path.split("?", 1)[0]
        body = PAGE2_HTML if path == "/page2" else TEST_HTML
        data = body.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)


def start_test_server():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _TestHandler)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    host, port = srv.server_address[0], srv.server_address[1]
    return srv, f"http://{host}:{port}"


def build_selftest_tasks(base_url, workers, seed=None):
    rnd = random.Random(seed if seed is not None else 20261223)
    tasks = []
    for i in range(workers):
        token = f"w{i:02d}-{rnd.randrange(10**6):06d}"
        color = ("blue", "red", "green")[i % 3]
        email = f"w{i:02d}@test.local"
        steps = [
            {"action": "fill", "selector": "#name", "value": token},
            {"action": "fill", "selector": "#email", "value": email},
            {"action": "select", "selector": "#color", "value": color},
            {"action": "click", "selector": "#go"},
            {"action": "expect_text", "selector": "#result", "equals": f"submitted:{token}:{email}:{color}"},
            {"action": "expect_value", "selector": "#name", "equals": token},
            # isolation: this fresh context holds only its own cookie
            {"action": "expect_js", "expr": "document.cookie", "equals": f"pool_token={token}"},
            {"action": "expect_js", "expr": "localStorage.getItem('lastName')", "equals": token},
            {"action": "click", "selector": "#to-page2"},
            {"action": "expect_text", "selector": "#p2h1", "equals": "Page 2"},
            {"action": "expect_text", "selector": "#p2storage", "equals": token},
            {"action": "eval", "expr": "location.pathname", "as": "path"},
            {"action": "eval", "expr": "document.cookie", "as": "cookie"},
        ]
        tasks.append({"url": base_url + "/", "token": token, "steps": steps})
    return tasks


# --------------------------------------------------------------------------- #
# Report helpers
# --------------------------------------------------------------------------- #
def _hostname():
    try:
        return socket.gethostname()
    except Exception:
        return "unknown"


def _playwright_info():
    info = {"playwright_installed": async_playwright is not None, "version": None, "chromium_bins": []}
    try:
        from importlib.metadata import version
        info["version"] = version("playwright")
    except Exception:
        pass
    roots = [os.environ.get("PLAYWRIGHT_BROWSERS_PATH", ""),
             os.path.expanduser("~/.cache/ms-playwright"),
             "/root/.cache/ms-playwright", "/home/user/.cache/ms-playwright",
             "/opt/browser-click-pool/ms-playwright"]
    seen = set()
    for r in roots:
        if not r or r in seen or not os.path.isdir(r):
            continue
        seen.add(r)
        for name in sorted(os.listdir(r)):
            if name.startswith(("chromium-", "chromium_headless_shell-")):
                for sub in ("chrome-linux64/chrome", "chrome-headless-shell-linux64/chrome-headless-shell",
                            "chrome-linux/chrome"):
                    p = os.path.join(r, name, sub)
                    if os.path.exists(p):
                        info["chromium_bins"].append(p)
    return info


def _percentile(vals, p):
    if not vals:
        return 0.0
    s = sorted(vals)
    k = max(0, min(len(s) - 1, int(round((p / 100.0) * (len(s) - 1)))))
    return s[k]


def _task_stats(results):
    ok_times = [r["elapsed_ms"] for r in results if r and r.get("ok")]
    return {
        "task_ms_min": round(min(ok_times), 1) if ok_times else 0,
        "task_ms_median": round(statistics.median(ok_times), 1) if ok_times else 0,
        "task_ms_p95": round(_percentile(ok_times, 95), 1),
        "task_ms_max": round(max(ok_times), 1) if ok_times else 0,
        "task_ms_avg": round(statistics.mean(ok_times), 1) if ok_times else 0,
    }


async def _run_stress(mode, args, tasks_factory):
    workers = args.workers
    if workers <= 0:
        print(json.dumps({"ok": False, "error": "--workers must be >= 1"}))
        return 2
    base = {
        "tool": "browser_click_pool", "version": VERSION, "mode": mode, "node": _hostname(),
        "ts": time.strftime("%Y-%m-%d %H:%M:%S %Z"), "workers": workers,
        "block_media": bool(args.block_media), "min_avail_mb": args.min_avail_mb,
        "cpu_cores": os.cpu_count(),
        "mem_total_mb": mem_total_mb(), "mem_avail_before_mb": mem_avail_mb(),
    }
    if async_playwright is None:
        base.update({"ok": False, "error": "playwright not installed"})
        print(json.dumps(base, ensure_ascii=False))
        return 2
    if base["mem_avail_before_mb"] < args.min_avail_mb:
        base.update({"ok": False, "error": f"memory_guard: avail {base['mem_avail_before_mb']}MB < {args.min_avail_mb}MB"})
        print(json.dumps(base, ensure_ascii=False))
        return 2

    srv = None
    if mode == "selftest":
        srv, base_url = start_test_server()
    sampler = ResourceSampler(interval=0.1)
    sampler.sample()  # baseline before launch

    pool = BrowserClickPool(
        workers=workers, block_media=args.block_media, min_avail_mb=args.min_avail_mb,
        timeout_ms=args.timeout_ms, locale=args.locale,
    )
    t_wall0 = time.perf_counter()
    try:
        await pool.start()
        # let the browser settle, take a baseline sample with zero pages
        await asyncio.sleep(0.6)
        sampler.sample()
        rss_base = sampler.samples[-1]["chromium_rss_mb"] if sampler.samples else 0.0

        sampler.start()
        if mode == "selftest":
            tasks = build_selftest_tasks(base_url, workers, seed=args.seed)
        elif mode == "smoke":
            tasks = tasks_factory(base_url=None)
        else:
            tasks = tasks_factory(base_url=None)
        t_run0 = time.perf_counter()
        results = await pool.run(tasks, hold_until_all_done=not args.no_hold,
                                 hold_seconds=args.hold_seconds)
        wall_run = time.perf_counter() - t_run0

        # drain: close contexts happened in run(); wait for browser to settle then sample
        await asyncio.sleep(0.5)
        sampler.sample()
        sampler.stop()
        await pool.close()
        await asyncio.sleep(0.4)
        sampler.sample()
    except Exception as e:  # noqa: BLE001
        try:
            sampler.stop()
        except Exception:
            pass
        try:
            await pool.close()
        except Exception:
            pass
        if srv is not None:
            srv.shutdown()
        base.update({"ok": False, "error": f"{type(e).__name__}: {str(e)[:500]}"})
        print(json.dumps(base, ensure_ascii=False))
        return 1

    if srv is not None:
        srv.shutdown()

    wall_total = time.perf_counter() - t_wall0
    ok = [r for r in results if r and r.get("ok")]
    failed = [r for r in results if not (r and r.get("ok"))]
    sam = sampler.summary()
    rss_peak = sam.get("chromium_rss_peak_mb", 0.0)
    rss_after = sampler.samples[-1]["chromium_rss_mb"] if sampler.samples else 0.0

    report = dict(base)
    report.update({
        "ok": len(failed) == 0 and len(ok) == len(results),
        "tasks_total": len(results),
        "tasks_ok": len(ok),
        "tasks_failed": len(failed),
        "success_rate": round(len(ok) / max(1, len(results)), 4),
        "wall_run_seconds": round(wall_run, 2),
        "wall_total_seconds": round(wall_total, 2),
        "throughput_tasks_per_sec": round(len(ok) / wall_run, 2) if wall_run > 0 else 0,
    })
    report.update(_task_stats(results))
    report["mem"] = {
        "avail_before_mb": base["mem_avail_before_mb"],
        "avail_min_mb": sam.get("avail_min_mb"),
        "avail_last_mb": sam.get("avail_last_mb"),
        "avail_after_close_mb": sampler.samples[-1]["avail_mb"] if sampler.samples else None,
        "chromium_rss_base_mb": rss_base,
        "chromium_rss_peak_mb": rss_peak,
        "chromium_rss_after_close_mb": rss_after,
        "chromium_procs_peak": sam.get("chromium_procs_peak"),
        "delta_peak_over_base_mb": round(rss_peak - rss_base, 1),
        "per_context_mb": round((rss_peak - rss_base) / max(1, workers), 1),
        "mem_avail_drop_mb": round(base["mem_avail_before_mb"] - (sam.get("avail_min_mb") or base["mem_avail_before_mb"]), 1),
        "guard_min_avail_mb": args.min_avail_mb,
        "guard_respected": (sam.get("avail_min_mb") is not None and sam["avail_min_mb"] >= args.min_avail_mb),
    }
    report["cpu"] = {
        "node_cpu_avg_pct": sam.get("node_cpu_avg_pct"),
        "node_cpu_peak_pct": sam.get("node_cpu_peak_pct"),
        "chromium_cpu_seconds": sam.get("chromium_cpu_seconds"),
        "chromium_cpu_avg_cores": round(sam.get("chromium_cpu_seconds", 0.0) / max(wall_run, 0.001), 2),
    }
    report["samples"] = sampler.samples[-1] if sampler.samples else {}

    if mode == "selftest":
        # Isolation proof: every task's own cookie / localStorage value equals its token only.
        iso_ok = 0
        for task, r in zip(tasks, results):
            if not (r and r.get("ok")):
                continue
            outs = r.get("outputs", {})
            token = task["token"]
            cookie_vals = [v for k, v in outs.items() if isinstance(v, str) and "pool_token=" in v]
            if cookie_vals and all(v == f"pool_token={token}" for v in cookie_vals):
                iso_ok += 1
        report["isolation"] = {"contexts_verified_isolated": iso_ok, "contexts_total": len(tasks),
                               "isolated": iso_ok == len(tasks)}
    if failed:
        report["failures"] = [{"idx": r["idx"], "error": r.get("error")} for r in failed[:10]]

    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            json.dump(report, f, ensure_ascii=False, indent=2)

    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["ok"] else 1


def cmd_info(args):
    pwinfo = _playwright_info()
    avail = mem_avail_mb()
    est = 80  # conservative per-context incremental MB (measured ~50-90)
    rec = max(0, (avail - args.min_avail_mb - 256) // est)
    info = {
        "tool": "browser_click_pool", "version": VERSION, "node": _hostname(),
        "hostname": _hostname(), "cpu_cores": os.cpu_count(),
        "mem_total_mb": mem_total_mb(), "mem_avail_mb": avail,
        "min_avail_mb": args.min_avail_mb,
        "recommended_workers": rec,
        "recommended_note": f"(avail - min_avail - 256) / 80MB; cap to a measured safe value",
        **pwinfo,
    }
    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            json.dump(info, f, ensure_ascii=False, indent=2)
    print(json.dumps(info, ensure_ascii=False, indent=2))
    return 0


def cmd_smoke(args):
    def factory(base_url=None):
        tasks = []
        for i in range(args.workers):
            steps = [
                {"action": "expect_js", "expr": "document.title", "equals": args.expect},
                {"action": "eval", "expr": "document.title", "as": "title"},
                {"action": "eval", "expr": "location.hostname", "as": "host"},
            ]
            tasks.append({"url": args.url, "steps": steps})
        return tasks
    return asyncio.run(_run_stress("smoke", args, factory))


def cmd_selftest(args):
    return asyncio.run(_run_stress("selftest", args, lambda base_url=None: []))


def cmd_run(args):
    with open(args.tasks, "r", encoding="utf-8") as f:
        tasks = json.load(f)
    if not isinstance(tasks, list):
        print(json.dumps({"ok": False, "error": "tasks file must be a JSON list"}))
        return 2
    if args.workers <= 0:
        args.workers = min(len(tasks), 8)

    def factory(base_url=None):
        return tasks
    return asyncio.run(_run_stress("run", args, factory))


def build_parser():
    p = argparse.ArgumentParser(description="browser click/input worker pool (1 Chromium + N isolated contexts)")
    p.add_argument("--version", action="version", version=VERSION)
    sub = p.add_subparsers(dest="cmd", required=True)

    def add_common(sp):
        sp.add_argument("--min-avail-mb", type=int, default=int(os.environ.get("BCP_MIN_AVAIL_MB", "512")),
                        help="memory guard: refuse to start/allocate below this MemAvailable (default 512; jakebot 4096)")
        sp.add_argument("--out", default=None, help="write JSON report to this path")

    info = sub.add_parser("info", help="show host resources + playwright presence")
    add_common(info)
    info.set_defaults(func=cmd_info)

    for name, func in (("selftest", cmd_selftest), ("smoke", cmd_smoke), ("run", cmd_run)):
        sp = sub.add_parser(name, help=name)
        add_common(sp)
        sp.add_argument("--workers", type=int, default=8)
        sp.add_argument("--block-media", action=argparse.BooleanOptionalAction, default=True)
        sp.add_argument("--timeout-ms", type=int, default=30000)
        sp.add_argument("--hold-seconds", type=float, default=1.5,
                        help="keep all contexts alive this long after all tasks finish (peak RAM sample)")
        sp.add_argument("--no-hold", action="store_true", default=False)
        sp.add_argument("--locale", default="ko-KR")
        if name == "selftest":
            sp.add_argument("--seed", type=int, default=20261223)
        if name == "smoke":
            sp.add_argument("--url", default="https://example.com/")
            sp.add_argument("--expect", default="Example Domain")
        if name == "run":
            sp.add_argument("--tasks", required=True)
        sp.set_defaults(func=func)
    return p


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
