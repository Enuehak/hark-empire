"""Auto agent · live UI + function audit (read-only).

Loads every public page of the jake-agent surface in a real Chromium and measures what
a person would notice: HTTP status/latency/expected markers, console errors, horizontal
overflow, and on the chat page the hkl dock/steer overlap and the caption contrast.
Screenshots land in out/screens/.

The exit code stays 0 even when a page is red: the coding half of the run still has to
happen, so the caller reads out/ui-report.json for "score" / "passed" / "issues".

Env:
  SITE_BASE      site root (default https://jakebot.v6.army)
  UI_VIEWPORTS   desktop | mobile | both (default both)
  UI_PAGES       optional pages, one "label|/path" per line (default home/chat/workers/mc)
  OUT_DIR        output directory (default out)
"""
import json
import math
import os
import re
import time
import urllib.error
import urllib.request
from pathlib import Path

OUT = Path(os.environ.get("OUT_DIR", "out"))
OUT.mkdir(parents=True, exist_ok=True)
SCREENS = OUT / "screens"
SCREENS.mkdir(parents=True, exist_ok=True)
BASE = (os.environ.get("SITE_BASE") or "https://jakebot.v6.army").rstrip("/")
UA = "hark-auto-agent/1.0 (+github actions)"
DESKTOP = {"width": 1440, "height": 900}
MOBILE = {"width": 390, "height": 844}
MOBILE_UA = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 "
    "(KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1"
)
DEFAULT_PAGES = [("home", "/"), ("chat", "/workspace/chats/new"),
                 ("workers", "/models/workers"), ("mc", "/mc/"),
                 ("relay", "/relay"), ("handoff", "/relay/handoff")]
MARKERS = {"home": "Kortix", "chat": "Kortix", "workers": "Worker", "mc": "LIVE",
           "relay": "릴레이", "handoff": "인수인계"}

CHECKS = []


def check(code, ok, points, detail):
    CHECKS.append({"code": code, "ok": bool(ok), "points": points, "detail": detail})
    return bool(ok)


def summarize_checks(checks):
    """Pure summary of check records: earned/possible points, score, failures.

    Malformed records (non-dict entries, non-numeric or negative points) are
    tolerated instead of crashing the report: they count as zero points.
    """
    earned = possible = 0.0
    failed = total = 0
    for entry in checks or []:
        if not isinstance(entry, dict):
            continue
        total += 1
        try:
            points = float(entry.get("points", 0))
        except (TypeError, ValueError):
            points = 0.0
        if not math.isfinite(points) or points < 0:
            points = 0.0
        possible += points
        if entry.get("ok"):
            earned += points
        else:
            failed += 1
    score = round(100 * earned / possible) if possible else 0
    earned = int(earned) if earned.is_integer() else earned
    possible = int(possible) if possible.is_integer() else possible
    return {"earned": earned, "possible": possible, "score": score,
            "failed": failed, "total": total}


def viewports():
    want = (os.environ.get("UI_VIEWPORTS") or "both").strip().lower()
    all_views = [("360", {"width": 360, "height": 800}, True),
                 ("768", {"width": 768, "height": 900}, True),
                 ("1440", {"width": 1440, "height": 900}, False)]
    if want == "desktop":
        return [all_views[-1]]
    if want == "mobile":
        return [all_views[0]]
    if want == "tablet":
        return [all_views[1]]
    return all_views


def viewport_area(viewport):
    """Viewport pixel area (width * height); 0 for missing/invalid/non-positive dims."""
    try:
        if isinstance(viewport, dict):
            width, height = viewport.get("width"), viewport.get("height")
        else:
            width, height = viewport
        width, height = int(width), int(height)
    except (TypeError, ValueError):
        return 0
    if width <= 0 or height <= 0:
        return 0
    return width * height


def pages():
    raw = (os.environ.get("UI_PAGES") or "").strip()
    if not raw:
        return DEFAULT_PAGES
    out = []
    for line in raw.splitlines():
        line = line.strip()
        if not line:
            continue
        label, _, path = line.partition("|")
        out.append((label.strip() or path.strip(), path.strip() or label.strip() or "/"))
    return out or DEFAULT_PAGES


def slug(text):
    return re.sub(r"[^a-zA-Z0-9]+", "_", text)[:50].strip("_") or "page"


def touch_target_ok(width, height, min_px=44):
    """True when a tap target meets the minimum size on both axes.

    Pure helper for UI audits: numeric strings are accepted, while booleans,
    None, non-numeric values, NaN, and infinities are rejected (False). An
    invalid or non-positive ``min_px`` also yields False rather than
    silently passing every target.
    """
    def _finite_number(value):
        if isinstance(value, bool) or value is None:
            return None
        try:
            number = float(value)
        except (TypeError, ValueError):
            return None
        return number if number - number == 0 else None

    w, h, minimum = _finite_number(width), _finite_number(height), _finite_number(min_px)
    if w is None or h is None or minimum is None or minimum <= 0:
        return False
    return w >= minimum and h >= minimum


def rect_offscreen(rect, viewport_width, viewport_height, margin=0):
    """Return True when *rect* extends beyond the viewport by over *margin* px.

    *rect* uses the browser ``getBoundingClientRect`` shape (``x``/``y`` plus
    ``right``/``bottom``). Missing, non-numeric, or inverted values count as
    offscreen so a UI audit fails closed instead of silently passing.
    """
    try:
        x = float(rect["x"])
        y = float(rect["y"])
        right = float(rect["right"])
        bottom = float(rect["bottom"])
        width = float(viewport_width)
        height = float(viewport_height)
        tolerance = max(0.0, float(margin))
    except (KeyError, TypeError, ValueError):
        return True
    if width <= 0 or height <= 0 or right < x or bottom < y:
        return True
    return (x < -tolerance or y < -tolerance
            or right > width + tolerance or bottom > height + tolerance)


def missing_screenshot_names(existing, labels, tags):
    """Expected ``<slug>-<tag>.png`` shot names not present in ``existing``.

    ``existing`` is an iterable of file names already on disk; ``labels`` and
    ``tags`` are the page labels and viewport tags a run should have shot.
    Returns the missing names sorted, with duplicates removed.
    """
    have = {str(name) for name in existing or []}
    want = {f"{slug(str(label))}-{tag}.png"
            for label in labels or [] for tag in tags or []}
    return sorted(want - have)


def contrast_meets_aa(ratio, minimum=4.6):
    """True when a measured text-contrast ratio meets the AA floor (default 4.6:1).

    Pure helper: a missing or non-numeric measurement never passes, so an
    unmeasured caption cannot silently count as readable.
    """
    if isinstance(ratio, bool) or ratio is None:
        return False
    try:
        return float(ratio) >= float(minimum)
    except (TypeError, ValueError):
        return False


def no_horizontal_overflow(overflow_px, tolerance_px=0):
    """True when measured horizontal overflow is within tolerance (pure helper).

    Non-numeric or negative measurements/tolerances are not a pass: a broken
    measurement must not be reported as a clean layout. Booleans are rejected
    even though bool is an int subclass.
    """
    if isinstance(overflow_px, (bool, str, bytes)) or isinstance(tolerance_px, (bool, str, bytes)):
        return False
    try:
        overflow = float(overflow_px)
        tolerance = float(tolerance_px)
    except (TypeError, ValueError):
        return False
    if overflow - overflow != 0 or tolerance - tolerance != 0:  # NaN/inf never passes
        return False
    if overflow < 0 or tolerance < 0:
        return False
    return overflow <= tolerance


def score_percent(earned, possible):
    """UI 점검 점수를 0~100 정수로 환산한다 (possible<=0이면 0)."""
    if possible <= 0:
        return 0
    return max(0, min(100, round(100 * earned / possible)))


def http(path, timeout=25):
    req = urllib.request.Request(BASE + path, headers={"User-Agent": UA})
    t0 = time.monotonic()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body = r.read(400000).decode("utf-8", "replace")
            return {"status": r.status, "ms": int((time.monotonic() - t0) * 1000), "body": body}
    except urllib.error.HTTPError as e:
        return {"status": e.code, "ms": int((time.monotonic() - t0) * 1000), "body": "",
                "error": str(e)}
    except Exception as e:  # noqa: BLE001 - any network fault is a finding, not a crash
        return {"status": 0, "ms": int((time.monotonic() - t0) * 1000), "body": "",
                "error": f"{type(e).__name__}: {e}"}


OVERFLOW = """() => {
  const de = document.documentElement;
  const wide = [...document.querySelectorAll('body *')].filter(e => {
    const r = e.getBoundingClientRect();
    return r.width > 0 && (r.right > innerWidth + 1 || r.left < -1) && !e.closest('pre,code,svg');
  }).slice(0, 4).map(e => (e.tagName.toLowerCase() + '.' + (e.className || '')).slice(0, 60));
  return {scrollWidth: de.scrollWidth, innerWidth: innerWidth,
          overflow: Math.max(0, de.scrollWidth - innerWidth), culprits: wide};
}"""

DOCK = """() => {
  const R = e => { if (!e) return null; const r = e.getBoundingClientRect();
    return {x: r.x, y: r.y, right: r.right, bottom: r.bottom}; };
  const ov = (a, b) => { if (!a || !b) return 0;
    const w = Math.min(a.right, b.right) - Math.max(a.x, b.x);
    const h = Math.min(a.bottom, b.bottom) - Math.max(a.y, b.y);
    return w > 0 && h > 0 ? Math.round(w * h) : 0; };
  const dockEl = document.getElementById('hkl-dock');
  const steerEl = document.getElementById('hkl-steer');
  const d = R(dockEl);
  const steer = steerEl && steerEl.classList.contains('on') ? R(steerEl) : null;
  const header = R(document.querySelector('header'));
  const form = R(document.querySelector('form'));
  const turn = document.querySelector('[data-assistant-turn]');
  const actions = turn ? R(turn.lastElementChild) : null;
  return {dock: !!dockEl,
          header: ov(d, header), steer: ov(d, steer), form: ov(d, form), actions: ov(d, actions),
          steerform: ov(steer, form),
          offscreen: d ? (d.x < -0.5 || d.right > innerWidth + 0.5 || d.y < -0.5
                          || d.bottom > innerHeight + 0.5) : false};
}"""

LAYOUT = """() => {
  const selector = 'a[href],button,input:not([type=hidden]),textarea,select,[role="button"],[role="link"],[tabindex]:not([tabindex="-1"])';
  const visible = [...document.querySelectorAll(selector)].filter(e => {
    const s = getComputedStyle(e), r = e.getBoundingClientRect();
    return s.display !== 'none' && s.visibility !== 'hidden' && Number(s.opacity) > 0
      && r.width > 0 && r.height > 0 && r.bottom > 0 && r.top < innerHeight
      && r.right > 0 && r.left < innerWidth;
  });
  const label = e => (e.getAttribute('aria-label') || e.innerText || e.value || e.title || e.tagName.toLowerCase())
    .replaceAll(String.fromCharCode(10), ' ').trim().slice(0, 80);
  const targets = visible.map((e, i) => {
    const r = e.getBoundingClientRect();
    return {i, tag: e.tagName.toLowerCase(), label: label(e), width: Math.round(r.width * 10) / 10,
      height: Math.round(r.height * 10) / 10, x: Math.round(r.x), y: Math.round(r.y)};
  });
  const undersized = targets.filter(t => t.width < 44 || t.height < 44)
    .map(t => ({tag:t.tag, label:t.label, width:t.width, height:t.height, x:t.x, y:t.y}));
  const overlaps = [];
  for (let i = 0; i < visible.length; i++) for (let j = i + 1; j < visible.length; j++) {
    const a = visible[i], b = visible[j];
    if (a.contains(b) || b.contains(a)) continue;
    const ar = a.getBoundingClientRect(), br = b.getBoundingClientRect();
    const width = Math.min(ar.right, br.right) - Math.max(ar.left, br.left);
    const height = Math.min(ar.bottom, br.bottom) - Math.max(ar.top, br.top);
    if (width >= 4 && height >= 4 && width * height >= 64) overlaps.push({
      first: label(a), second: label(b), area: Math.round(width * height),
      first_tag: a.tagName.toLowerCase(), second_tag: b.tagName.toLowerCase()
    });
  }
  return {viewport: {width: innerWidth, height: innerHeight}, target_count: targets.length,
    undersized_count: undersized.length, undersized: undersized.slice(0, 100),
    overlap_count: overlaps.length, overlaps: overlaps.slice(0, 100)};
}"""

CONTRAST = """() => {
  const parse = c => { const m = /rgba?\\(([^)]+)\\)/.exec(c || ''); if (!m) return null;
    const p = m[1].split(',').map(Number);
    return {r: p[0], g: p[1], b: p[2], a: p.length > 3 ? p[3] : 1}; };
  const lin = v => { v /= 255; return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); };
  const lum = c => 0.2126 * lin(c.r) + 0.7152 * lin(c.g) + 0.0722 * lin(c.b);
  const bgOf = el => { let e = el, acc = null;
    while (e) { const p = parse(getComputedStyle(e).backgroundColor);
      if (p && p.a > 0) { if (p.a >= 0.99) return p; acc = acc || p; }
      e = e.parentElement; }
    return acc || {r: 6, g: 7, b: 12, a: 1}; };
  const blend = (f, b) => ({r: f.r * f.a + b.r * (1 - f.a), g: f.g * f.a + b.g * (1 - f.a),
                            b: f.b * f.a + b.b * (1 - f.a), a: 1});
  const ratio = (f, b) => { f = blend(f, b); const a = lum(f), c = lum(b);
    return (Math.max(a, c) + 0.05) / (Math.min(a, c) + 0.05); };
  let min = 99, worst = '';
  const w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  let n;
  while ((n = w.nextNode())) {
    const t = (n.textContent || '').trim();
    if (!t) continue;
    const el = n.parentElement;
    if (!el || el.closest('pre,code,svg,script,style,textarea')) continue;
    const cs = getComputedStyle(el);
    if (cs.visibility === 'hidden' || cs.display === 'none' || Number(cs.opacity) < 0.05) continue;
    const f = parse(cs.color);
    if (!f || f.a < 0.05) continue;
    const r = el.getBoundingClientRect();
    if (r.width < 2 || r.height < 2 || r.bottom < 0 || r.top > innerHeight) continue;
    const v = ratio(f, bgOf(el));
    if (v < min) { min = v; worst = t.slice(0, 40); }
  }
  return {min: min === 99 ? null : Math.round(min * 100) / 100, worst: worst};
}"""


def measure(browser, label, path, viewport, tag, mobile=False):
    ctx_kw = {"viewport": viewport, "locale": "ko-KR", "ignore_https_errors": True}
    if mobile:
        ctx_kw.update({"is_mobile": True, "has_touch": True, "device_scale_factor": 2,
                       "user_agent": MOBILE_UA})
    ctx = browser.new_context(**ctx_kw)
    page = ctx.new_page()
    errors = []
    page.on("console", lambda m: errors.append(m.text[:160])
            if m.type == "error" and "Failed to load resource" not in m.text else None)
    page.on("pageerror", lambda e: errors.append("pageerror: " + str(e)[:160]))
    url = BASE + path
    t0 = time.monotonic()
    info = {"label": label, "path": path, "viewport": tag, "url": url}
    try:
        resp = page.goto(url, wait_until="domcontentloaded", timeout=45000)
        page.wait_for_timeout(2200 if not mobile else 2500)
        info["status"] = resp.status if resp else 0
        info["auth_required"] = label in ("chat", "home") and page.url.split("?")[0] == BASE + "/auth"
        info["load_ms"] = int((time.monotonic() - t0) * 1000)
        info["title"] = page.title()
        info["overflow"] = page.evaluate(OVERFLOW)
        info["layout"] = page.evaluate(LAYOUT)
        shot = SCREENS / f"{slug(label)}-{tag}.png"
        page.screenshot(path=str(shot))
        info["shot"] = shot.name
        if label == "chat" and not info["auth_required"]:
            # open one real thread when the home screen lists them, so bubbles and the
            # composer are actually rendered while we measure
            try:
                href = page.evaluate("""() => {
                  const a = [...document.querySelectorAll('a[href*="/workspace/chats/"]')]
                    .filter(x => !/\\/new$/.test(x.getAttribute('href')))
                    .map(x => x.getAttribute('href'))[0];
                  return a || null; }""")
                if href:
                    page.goto(BASE + href, wait_until="domcontentloaded", timeout=45000)
                    page.wait_for_timeout(2000)
                    info["thread"] = href
                    page.screenshot(path=str(SCREENS / f"{slug(label)}-thread-{tag}.png"))
            except Exception as e:  # noqa: BLE001
                info["thread_error"] = f"{type(e).__name__}: {str(e)[:120]}"
            info["dock"] = page.evaluate(DOCK)
            info["contrast"] = page.evaluate(CONTRAST)
    except Exception as e:  # noqa: BLE001 - a broken page is a finding
        info["error"] = f"{type(e).__name__}: {str(e)[:200]}"
    info["console_errors"] = sorted(set(errors))[:10]
    ctx.close()
    return info


def main():
    CHECKS.clear()
    t_start = time.monotonic()
    started = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    results, issues = [], []
    wanted, views = pages(), viewports()

    # ---- 1. plain HTTP surface (no browser needed) ----
    for label, path in wanted:
        r = http(path)
        marker = MARKERS.get(label, "")
        if label in ("home", "chat") and "DeerFlow" in r["body"] and marker not in r["body"]:
            marker = "DeerFlow"
        ok = r["status"] == 200 and (not marker or marker in r["body"])
        results.append({"label": label, "path": path,
                        "http": {"status": r["status"], "ms": r["ms"], "marker": marker,
                                 "error": r.get("error", "")}})
        detail = f"GET {path} -> {r['status']} in {r['ms']}ms"
        if r["status"] == 200 and marker and marker not in r["body"]:
            detail += f" (marker '{marker}' missing)"
        check(f"http_{label}", ok, 10, detail)
        if not ok:
            issues.append(f"{path}: HTTP {r['status']}"
                          + (f" ({r['error']})" if r.get("error") else "")
                          + (f", expected marker '{marker}'" if r["status"] == 200 else ""))
        slow = r["ms"] > 3000
        check(f"latency_{label}", not slow, 2, f"{path} {r['ms']}ms")
        if slow:
            issues.append(f"{path}: {r['ms']}ms response, over the 3000ms budget")

    # ---- 2. real browser at the requested viewport(s) ----
    browser_error = ""
    try:
        from playwright.sync_api import sync_playwright
    except Exception as e:  # noqa: BLE001
        browser_error = f"playwright import failed: {e}"
        sync_playwright = None

    if sync_playwright:
        try:
            with sync_playwright() as pw:
                browser = pw.chromium.launch(args=["--no-sandbox"])
                for label, path in wanted:
                    for tag, vp, mobile in views:
                        info = measure(browser, label, path, vp, tag, mobile)
                        for rec in results:
                            if rec["label"] == label and rec["path"] == path:
                                rec.setdefault("browser", {})[tag] = info
                        if info.get("error"):
                            issues.append(f"{path} ({tag}): {info['error']}")
                            continue
                        ov = info.get("overflow") or {}
                        over = ov.get("overflow", 0)
                        check(f"hscroll_{label}_{tag}", over <= 0, 2,
                              f"{path} {tag} overflow {over}px"
                              + (f" {ov.get('culprits')}" if over > 0 else ""))
                        if over > 0:
                            issues.append(f"{path} ({tag}): horizontal overflow {over}px "
                                          f"from {ov.get('culprits') or 'unknown element'}")
                        layout = info.get("layout") or {}
                        small = layout.get("undersized") or []
                        overlaps = layout.get("overlaps") or []
                        check(f"touch_targets_{label}_{tag}", not small, 4,
                              f"{len(small)} target(s) below 44px at {layout.get('viewport', {}).get('width')}px")
                        check(f"target_overlap_{label}_{tag}", not overlaps, 4,
                              f"{len(overlaps)} actionable overlap(s) at {layout.get('viewport', {}).get('width')}px")
                        if small:
                            issues.append(f"{path} ({tag}): {len(small)} target(s) below 44px: {small[:5]}")
                        if overlaps:
                            issues.append(f"{path} ({tag}): {len(overlaps)} actionable overlap(s): {overlaps[:5]}")
                        if label == "chat" and info.get("auth_required"):
                            issues.append(f"chat ({tag}): authentication required to verify the composer")
                        elif label == "chat":
                            dock = info.get("dock") or {}
                            areas = [dock.get(k) or 0 for k in
                                     ("header", "steer", "form", "actions", "steerform")]
                            if dock.get("dock"):
                                check(f"dock_overlap_{tag}", all(a == 0 for a in areas)
                                      and not dock.get("offscreen"), 8,
                                      f"dock overlap {areas}, offscreen {dock.get('offscreen')}")
                                if not all(a == 0 for a in areas):
                                    issues.append(f"chat ({tag}): hkl dock overlaps the "
                                                  f"layout {areas}px2")
                                if dock.get("offscreen"):
                                    issues.append(f"chat ({tag}): hkl dock is partly outside "
                                                  "the viewport")
                            con = info.get("contrast") or {}
                            if con.get("min") is not None:
                                check(f"caption_contrast_{tag}", con["min"] >= 4.6, 6,
                                      f"min text contrast {con['min']}:1 ({con.get('worst')})")
                                if con["min"] < 4.6:
                                    issues.append(f"chat ({tag}): text contrast {con['min']}:1 "
                                                  f"for '{con.get('worst')}' (AA needs 4.6:1)")
                        errs = info.get("console_errors") or []
                        check(f"console_clean_{label}_{tag}", not errs, 3,
                              f"{len(errs)} console errors")
                        if errs:
                            issues.append(f"{path} ({tag}): console errors {errs[:3]}")
                browser.close()
        except Exception as e:  # noqa: BLE001
            browser_error = f"{type(e).__name__}: {str(e)[:200]}"

    shots = sorted(p.name for p in SCREENS.glob("*.png"))
    check("screenshots", len(shots) >= len(wanted) * len(views), 8, f"{len(shots)} screenshots")

    summary = summarize_checks(CHECKS)
    score = summary["score"]
    report = {
        "kind": "ui-audit",
        "base": BASE,
        "viewports": [v[0] for v in views],
        "started": started,
        "finished": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "score": score,
        "passed": score >= 90 and not browser_error,
        "checks": CHECKS,
        "issues": issues,
        "browser_error": browser_error,
        "pages": results,
        "viewport_findings": [{"label": rec["label"], "path": rec["path"], "viewport": tag,
                               "layout": info.get("layout", {})}
                              for rec in results for tag, info in rec.get("browser", {}).items()],
        "screenshots": shots,
    }
    (OUT / "ui-report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1))

    lines = [(f"### UI 자동 점검 ({'/'.join(v[0] for v in views)})"
             f" — {score}/100 ({'통과' if report['passed'] else '개선 필요'})"), "",
             f"- 대상: {', '.join(p for _, p in wanted)}",
             f"- 실패 항목: {summary['failed']}/{summary['total']}",
             f"- 스크린샷: {len(shots)}장 (artifact)",
             f"- 소요: {time.monotonic() - t_start:.0f}s"]
    if browser_error:
        lines.append(f"- 브라우저 오류: {browser_error}")
    if issues:
        lines += ["", "**발견한 문제**"] + [f"- {i}" for i in issues[:20]]
    else:
        lines += ["", "발견한 문제 없음."]
    md = "\n".join(lines) + "\n"
    (OUT / "ui-result.md").write_text(md)
    step = os.environ.get("GITHUB_STEP_SUMMARY")
    if step:
        with open(step, "a") as f:
            f.write(md)
    print(md)
    print(json.dumps({"score": score, "passed": report["passed"], "issues": len(issues)}))


if __name__ == "__main__":
    main()


def rect_overlap_touch_verdict(a, b, min_touch=44):
    """Pure verdict for two rects: overlap area plus the 44px touch-target rule.

    Each rect is a mapping like the DOCK probe returns (``x``/``y``/``right``/
    ``bottom``); ``left``/``top`` and ``width``/``height`` spellings are also
    accepted. Touching edges count as no overlap. A missing, non-numeric, or
    non-finite rect never overlaps and never passes the touch rule. Returns
    ``{"overlap_area", "overlap_width", "overlap_height", "overlaps",
    "a_touch_ok", "b_touch_ok", "min_touch", "ok"}`` where ``ok`` means no
    overlap and both rects are at least ``min_touch`` px wide and tall.
    """
    def norm(rect):
        if not isinstance(rect, dict):
            return None
        try:
            x = float(rect.get("x", rect.get("left")))
            y = float(rect.get("y", rect.get("top")))
            right = float(rect["right"]) if "right" in rect else x + float(rect["width"])
            bottom = float(rect["bottom"]) if "bottom" in rect else y + float(rect["height"])
        except (TypeError, ValueError, KeyError):
            return None
        if not all(math.isfinite(v) for v in (x, y, right, bottom)):
            return None
        return x, y, right, bottom

    try:
        need = float(min_touch)
    except (TypeError, ValueError):
        need = 44.0
    if not math.isfinite(need) or need < 0:
        need = 44.0
    ra, rb = norm(a), norm(b)
    width = height = 0.0
    if ra and rb:
        width = max(0.0, min(ra[2], rb[2]) - max(ra[0], rb[0]))
        height = max(0.0, min(ra[3], rb[3]) - max(ra[1], rb[1]))
        if width == 0 or height == 0:
            width = height = 0.0
    area = width * height
    a_ok = bool(ra) and (ra[2] - ra[0]) >= need and (ra[3] - ra[1]) >= need
    b_ok = bool(rb) and (rb[2] - rb[0]) >= need and (rb[3] - rb[1]) >= need
    return {"overlap_area": round(area, 2), "overlap_width": round(width, 2),
            "overlap_height": round(height, 2), "overlaps": area > 0,
            "a_touch_ok": a_ok, "b_touch_ok": b_ok, "min_touch": need,
            "ok": area == 0 and a_ok and b_ok}


def heading_order_verdict(levels):
    """Pure verdict for a page's heading levels in document order.

    ``levels`` is an iterable of heading levels as ints (``1``..``6``) or
    tag strings (``"h1"``..``"h6"``, case-insensitive). A valid outline
    starts at ``h1``, contains exactly one ``h1``, and never jumps down
    more than one level at a time (``h2`` -> ``h4`` skips ``h3``); jumping
    back up any amount is fine. Invalid entries are counted and fail the
    verdict. Returns ``{"levels", "count", "h1_count", "skips", "invalid",
    "starts_with_h1", "ok"}`` where each skip is ``{"index", "from", "to"}``
    using the position in the cleaned level list.
    """
    cleaned, invalid = [], 0
    if levels is None or isinstance(levels, (str, bytes, dict)):
        return {"levels": [], "count": 0, "h1_count": 0, "skips": [],
                "invalid": 1, "starts_with_h1": False, "ok": False}
    try:
        items = list(levels)
    except TypeError:
        return {"levels": [], "count": 0, "h1_count": 0, "skips": [],
                "invalid": 1, "starts_with_h1": False, "ok": False}
    for item in items:
        level = None
        if isinstance(item, bool):
            level = None
        elif isinstance(item, int):
            level = item
        elif isinstance(item, float) and item.is_integer():
            level = int(item)
        elif isinstance(item, str):
            text = item.strip().lower()
            if len(text) == 2 and text[0] == "h" and text[1].isdigit():
                level = int(text[1])
            elif text.isdigit():
                level = int(text)
        if level is None or not 1 <= level <= 6:
            invalid += 1
        else:
            cleaned.append(level)
    skips = [{"index": i, "from": cleaned[i - 1], "to": cleaned[i]}
             for i in range(1, len(cleaned)) if cleaned[i] > cleaned[i - 1] + 1]
    h1_count = cleaned.count(1)
    starts = bool(cleaned) and cleaned[0] == 1
    return {"levels": cleaned, "count": len(cleaned), "h1_count": h1_count,
            "skips": skips, "invalid": invalid, "starts_with_h1": starts,
            "ok": bool(cleaned) and starts and h1_count == 1
            and not skips and invalid == 0}


def contrast_ratio_verdict(foreground, background, large_text=False):
    """Pure WCAG contrast verdict for a foreground/background colour pair.

    Colours may be ``#rgb``/``#rrggbb`` hex strings (``#`` optional) or
    3-tuples/lists of 0-255 channel values. Relative luminance follows
    WCAG 2.x (sRGB linearisation, 0.2126/0.7152/0.0722 weights) and the
    ratio is ``(lighter + 0.05) / (darker + 0.05)``. AA needs 4.5:1 for
    normal text and 3:1 for large text; AAA needs 7:1 / 4.5:1. An
    unparseable colour never passes. Returns ``{"ratio",
    "foreground_luminance", "background_luminance", "aa_threshold",
    "aaa_threshold", "aa", "aaa", "ok"}`` where ``ok`` means AA passes
    and the numeric fields are ``None`` for invalid input.
    """
    def parse(colour):
        if isinstance(colour, str):
            text = colour.strip().lstrip("#")
            if len(text) == 3:
                text = "".join(ch * 2 for ch in text)
            if len(text) != 6:
                return None
            try:
                return tuple(int(text[i:i + 2], 16) for i in (0, 2, 4))
            except ValueError:
                return None
        if isinstance(colour, (tuple, list)) and len(colour) == 3:
            channels = []
            for value in colour:
                if isinstance(value, bool):
                    return None
                try:
                    number = float(value)
                except (TypeError, ValueError):
                    return None
                if not math.isfinite(number) or not 0 <= number <= 255:
                    return None
                channels.append(number)
            return tuple(channels)
        return None

    def luminance(rgb):
        total = 0.0
        for channel, weight in zip(rgb, (0.2126, 0.7152, 0.0722)):
            scaled = channel / 255.0
            linear = (scaled / 12.92 if scaled <= 0.03928
                      else ((scaled + 0.055) / 1.055) ** 2.4)
            total += weight * linear
        return total

    aa_need = 3.0 if large_text else 4.5
    aaa_need = 4.5 if large_text else 7.0
    fg, bg = parse(foreground), parse(background)
    if fg is None or bg is None:
        return {"ratio": None, "foreground_luminance": None,
                "background_luminance": None, "aa_threshold": aa_need,
                "aaa_threshold": aaa_need, "aa": False, "aaa": False,
                "ok": False}
    fg_lum, bg_lum = luminance(fg), luminance(bg)
    lighter, darker = max(fg_lum, bg_lum), min(fg_lum, bg_lum)
    ratio = (lighter + 0.05) / (darker + 0.05)
    return {"ratio": round(ratio, 2),
            "foreground_luminance": round(fg_lum, 4),
            "background_luminance": round(bg_lum, 4),
            "aa_threshold": aa_need, "aaa_threshold": aaa_need,
            "aa": ratio >= aa_need, "aaa": ratio >= aaa_need,
            "ok": ratio >= aa_need}


def accessible_name_coverage_verdict(elements):
    """Pure verdict for accessible names of interactive UI elements.

    ``elements`` is an iterable of mappings (or plain name strings). For a
    mapping the accessible name is the first non-blank value among
    ``aria-label``/``aria_label``, ``aria-labelledby``/
    ``aria_labelledby``, ``text``/``text_content``/``inner_text``,
    ``alt``, ``title`` and ``value``; ``placeholder`` alone deliberately
    does not count, since it disappears once the field has input and is
    not a reliable accessible name. Whitespace is collapsed. Returns
    ``{"count", "named", "missing", "missing_count", "coverage",
    "duplicate_names", "invalid", "ok"}`` where ``missing`` holds the
    indices without a name, ``coverage`` is ``named / count`` (``0.0``
    when empty), ``duplicate_names`` lists case-insensitively repeated
    names, and ``ok`` means at least one element and none missing.

    Example:
        >>> accessible_name_coverage_verdict(
        ...     [{"aria-label": "Send"}, {"text": "  Cancel "}])["ok"]
        True
        >>> accessible_name_coverage_verdict(
        ...     [{"placeholder": "Search"}, {"alt": ""}])["missing"]
        [0, 1]
    """
    keys = ("aria-label", "aria_label", "aria-labelledby",
            "aria_labelledby", "text", "text_content", "inner_text",
            "alt", "title", "value")
    if elements is None or isinstance(elements, (str, bytes, dict)):
        return {"count": 0, "named": 0, "missing": [], "missing_count": 0,
                "coverage": 0.0, "duplicate_names": [], "invalid": 1,
                "ok": False}
    try:
        items = list(elements)
    except TypeError:
        return {"count": 0, "named": 0, "missing": [], "missing_count": 0,
                "coverage": 0.0, "duplicate_names": [], "invalid": 1,
                "ok": False}
    names, missing, invalid = [], [], 0
    for index, item in enumerate(items):
        name = ""
        if isinstance(item, str):
            name = " ".join(item.split())
        elif isinstance(item, dict):
            for key in keys:
                value = item.get(key)
                if isinstance(value, str) and value.split():
                    name = " ".join(value.split())
                    break
        else:
            invalid += 1
        if name:
            names.append(name)
        else:
            missing.append(index)
    seen, duplicates = {}, []
    for name in names:
        folded = name.casefold()
        if folded in seen and seen[folded] not in duplicates:
            duplicates.append(seen[folded])
        seen.setdefault(folded, name)
    count = len(items)
    return {"count": count, "named": len(names), "missing": missing,
            "missing_count": len(missing),
            "coverage": round(len(names) / count, 4) if count else 0.0,
            "duplicate_names": duplicates, "invalid": invalid,
            "ok": bool(count) and not missing and invalid == 0}
