"""QA부 E2E checks: load, console errors, failed requests, expected text, screenshots, broken links."""
import re
import time
import urllib.parse

import requests
from common import load_for_capture
from conftest import EXPECT, OUT


def slug(u): return re.sub(r"[^a-zA-Z0-9]+", "_", u)[:80]
def test_page_loads_and_screens(browser, url, record):
    errs, failed = [], []
    for name, vp in [("desktop", {"width": 1366, "height": 900}), ("mobile", {"width": 390, "height": 844})]:
        ctx = browser.new_context(viewport=vp, ignore_https_errors=True); pg = ctx.new_page()
        pg.on("console", lambda m: m.type == "error" and errs.append(m.text[:300]))
        pg.on("pageerror", lambda e: errs.append("pageerror: " + str(e)[:300]))
        pg.on("requestfailed", lambda r: failed.append(r.url[:200]))
        t0 = time.monotonic()
        resp = load_for_capture(pg, url)
        ms = int((time.monotonic() - t0) * 1000)
        assert resp is not None and resp.status < 400, f"{name} HTTP {resp.status if resp else 'none'}"
        pg.screenshot(path=str(OUT / "shots" / f"{slug(url)}_{name}.png"), full_page=True)
        if name == "desktop":
            record(url, "status", resp.status if resp else None); record(url, "load_ms", ms); record(url, "title", pg.title())
            body = pg.inner_text("body")
            missing = [e for e in EXPECT if e not in body]; record(url, "expect_missing", missing)
            links = list(dict.fromkeys(pg.eval_on_selector_all("a[href]", "els => els.map(e => e.href)")))
        ctx.close()
    record(url, "console_errors", sorted(set(errs))[:30]); record(url, "failed_requests", sorted(set(failed))[:30])
    host = urllib.parse.urlparse(url).netloc; broken = []
    for l in [l for l in links if urllib.parse.urlparse(l).netloc == host][:30]:
        try:
            r = requests.get(l, timeout=15, allow_redirects=True)
            if r.status_code >= 400: broken.append(f"{r.status_code} {l}")
        except requests.RequestException as e: broken.append(f"ERR {l} {e.__class__.__name__}")
    record(url, "broken_links", broken)
    assert not missing, f"expected text missing: {missing}"
    assert not broken, f"broken same-origin links: {broken}"
def test_no_console_errors(browser, url):
    ctx = browser.new_context(ignore_https_errors=True); pg = ctx.new_page(); errs = []
    pg.on("pageerror", lambda e: errs.append(str(e)[:300]))
    load_for_capture(pg, url)
    ctx.close()
    assert not errs, f"uncaught JS errors: {errs}"
