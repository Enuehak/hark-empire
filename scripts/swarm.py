"""🪳 병렬 스웜 샤드 러너 (cockroach-swarm).

한 잡 = 한 측정. `github/workflows/cockroach-swarm.yml` 이 20개 샤드를 동시에 띄우고,
각 샤드는 자기 결론만 `out/shard-<id>.json` 에 남긴다. 20장을 모아 요약·인텔 문서·
`govern/ops-requests/` 를 만드는 것이 `aggregate` 다.

무엇을 하지 않는가
  - 로그인·쿠키·비밀값을 읽지 않는다. 공개 표면(jakebot.v6.army)과 공개 저장소만 본다.
  - 남의 AI 웹 채팅창을 긁거나 한도를 우회하지 않는다. 인텔은 GitHub 공개 검색 API 만 쓴다.
  - 저장소에 비밀을 쓰지 않는다. 집계 PR 에는 요약·요청 JSON 만 들어간다.

쓰는 법
  python scripts/swarm.py shard --shard ui-desktop-home --kind ui --page "/" --viewport desktop
  python scripts/swarm.py aggregate --artifacts artifacts
"""
from __future__ import annotations

import argparse
import json
import os
import re
import statistics
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(os.environ.get("REPO_ROOT") or Path(__file__).resolve().parents[1]).resolve()
OUT = Path(os.environ.get("OUT_DIR", "out"))
BASE = (os.environ.get("SITE_BASE") or "https://jakebot.v6.army").rstrip("/")
UA = "hark-cockroach-swarm/1.0 (+github actions)"
OUT.mkdir(parents=True, exist_ok=True)

# 표면: 첫 화면, 새 대화, 워커 현황판, 마크 라이브
PAGES = [("home", "/"), ("chat", "/workspace/chats/new"),
         ("workers", "/models/workers"), ("mc", "/mc/")]
MARKERS = {"home": "Jake", "chat": "Jake", "workers": "Worker", "mc": "LIVE"}
VIEWPORTS = {
    "desktop": {"size": {"width": 1440, "height": 900}, "mobile": False},
    "mobile": {"size": {"width": 390, "height": 844}, "mobile": True},
}
MOBILE_UA = ("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 "
             "(KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1")

# 생존 프로브: 공개 GET 엔드포인트 6곳
PROBES = [("home", "/", "html", "Jake"),
          ("workers-ui", "/models/workers", "html", "Worker"),
          ("mc-live", "/mc/", "html", "LIVE"),
          ("conv-health", "/models/api/conv/health", "json", ""),
          ("unattended", "/models/api/unattended", "json", ""),
          ("pulse", "/models/api/pulse", "json", "pool")]

TTFB_BUDGET_MS = 2000  # 러너는 미국에서 잰다: 서울 500ms ↔ 러너 1.3s (한·미 왕복 포함)
TOTAL_BUDGET_MS = 3000
FCP_BUDGET_MS = 2500
LCP_BUDGET_MS = 2500
CLS_BUDGET = 0.10
TOUCH_MIN_PX = 44
CONTRAST_AA = 4.5
CONTRAST_LARGE = 3.0


# ────────────────────────────── 공통 ──────────────────────────────
def now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def finding(area: str, item: str, detail: str, fix: str = "", severity: str = "warn") -> dict:
    return {"severity": severity, "area": area, "item": item, "detail": detail[:600], "fix": fix[:400]}


# ────────────────────────── 아티팩트 접근 (깨진 샤드 방어) ──────────────────────────
# 샤드 JSON 은 여러 러너가 따로 쓰고 aggregated 잡이 내려받는다. 한 장이라도 형식이
# 어긋나면 집계 전체가 죽으면 안 된다 — 집계는 마지막 보고자이기 때문에, 한 장 때문에
# 나머지 19장의 실측을 잃는 것이 가장 나쁜 결말이다. 그래서 읽는 쪽을 전부 방어적으로 둔다.
def dicts(items) -> list:
    """dict 원소만 남긴다 (문자열·None·리스트 원소는 버린다)."""
    return [item for item in (items if isinstance(items, list) else []) if isinstance(item, dict)]


def record_name(rec) -> str:
    """샤드 이름. 없거나 형식이 틀리면 '?' — 절대 예외를 내지 않는다."""
    name = rec.get("shard") if isinstance(rec, dict) else None
    return name.strip() if isinstance(name, str) and name.strip() else "?"


def record_findings(rec) -> list:
    return dicts(rec.get("findings")) if isinstance(rec, dict) else []


def record_metrics(rec) -> dict:
    metrics = rec.get("metrics") if isinstance(rec, dict) else None
    return metrics if isinstance(metrics, dict) else {}


def shard_summary_line(rec) -> str:
    """샤드 레코드 한 줄 요약. 형식이 틀린 레코드도 예외 없이 요약한다."""
    findings = record_findings(rec)
    errors = sum(1 for f in findings if severity_of(f) == "error")
    warns = sum(1 for f in findings if severity_of(f) == "warn")
    ok = rec.get("ok") is True if isinstance(rec, dict) else False
    kind = rec.get("kind") if isinstance(rec, dict) else None
    kind = kind.strip() if isinstance(kind, str) and kind.strip() else "?"
    head = "✅" if ok and not errors else "⛔" if not ok else "⚠️"
    return f"{head} {record_name(rec)} ({kind}) 오류 {errors} / 경고 {warns}"


def severity_of(finding, default: str = "warn") -> str:
    severity = finding.get("severity") if isinstance(finding, dict) else None
    return severity if isinstance(severity, str) and severity else default


def _console(text: str) -> None:
    """콘솔 출력 한 줄. 인코딩이 안 맞거나 파이프가 끊겨도 샤드 결론을 버리지 않는다.
    (ASCII 로케일에서 이모지·한글 print 가 UnicodeEncodeError 로 죽던 경로)"""
    try:
        print(text)
    except UnicodeEncodeError:
        enc = getattr(sys.stdout, "encoding", None) or "ascii"
        try:
            print(text.encode(enc, "replace").decode(enc, "replace"))
        except (OSError, ValueError):
            pass
    except (OSError, ValueError):
        pass


def emit(shard: str, kind: str, ok: bool, metrics: dict, findings: list | None = None,
         note: str = "") -> dict:
    """샤드 결론 한 장. ok=False 는 '측정 자체를 못 했다'는 뜻이고,
    측정은 했는데 나쁜 값이 나온 것은 metrics/findings 로 남긴다."""
    findings = dicts(findings)
    metrics = metrics if isinstance(metrics, dict) else {}
    rec = {"shard": shard, "kind": kind, "base": BASE, "ok": bool(ok),
           "metrics": metrics, "findings": findings, "note": note, "finished": now()}
    # 결론 JSON 은 샤드의 본 산출물이다. 디스크·경로·직렬화 문제로 못 써도 emit 이 예외로
    # 끝나면 이미 잰 측정값과 아래 요약까지 함께 잃는다 — 경고를 남기고 rec 는 돌려준다.
    try:
        OUT.mkdir(parents=True, exist_ok=True)
        (OUT / f"shard-{shard}.json").write_text(
            json.dumps(rec, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    except (OSError, TypeError, ValueError, RecursionError) as exc:
        _console(f"[warn] shard json not written: {type(exc).__name__}: {exc}")

    def summary_text(value):
        try:
            return str(value)
        except (TypeError, ValueError, RecursionError):
            return "[unavailable]"

    errors = [f for f in findings if severity_of(f) == "error"]
    warns = [f for f in findings if severity_of(f) == "warn"]
    head = ("✅" if ok and not errors else "⛔" if not ok else "⚠️")
    lines = [f"### {head} `{shard}` ({kind})", ""]
    if note:
        lines += [f"- {summary_text(note)}", ""]
    for k, v in metrics.items():
        lines.append(f"- {summary_text(k)}: {summary_text(v)}")
    if findings:
        lines += ["", f"**발견 {len(findings)}건** (오류 {len(errors)} / 경고 {len(warns)})"]
        for f in findings[:12]:
            item = summary_text(f.get("item", ""))
            detail = summary_text(f.get("detail", ""))
            fix = f.get("fix")
            lines.append(f"- [{severity_of(f)}] {item} — {detail}"
                         + (f" → {summary_text(fix)}" if fix else ""))
    md = "\n".join(lines) + "\n"
    # 결론 JSON 은 이미 남았다. 사람이 읽는 사본을 못 써도 샤드 결과를 버리지 않는다.
    try:
        (OUT / f"shard-{shard}.md").write_text(md, encoding="utf-8")
    except (OSError, ValueError) as exc:
        _console(f"[warn] shard summary not written (artifact): {type(exc).__name__}: {exc}")
    step = os.environ.get("GITHUB_STEP_SUMMARY")
    if step:
        try:
            with open(step, "a", encoding="utf-8") as fh:
                fh.write(md + "\n")
        except (OSError, ValueError) as exc:
            _console(f"[warn] shard summary not written (step): {type(exc).__name__}: {exc}")
    _console(md)
    return rec


# ────────────────────────────── 브라우저 ──────────────────────────────
OVERFLOW_JS = """() => {
  const de = document.documentElement;
  const wide = [...document.querySelectorAll('body *')].filter(e => {
    const r = e.getBoundingClientRect();
    return r.width > 0 && (r.right > innerWidth + 1 || r.left < -1) && !e.closest('pre,code,svg');
  }).slice(0, 4).map(e => (e.tagName.toLowerCase() + '.' + String(e.className || '')).slice(0, 60));
  return {scrollWidth: de.scrollWidth, innerWidth: innerWidth,
          overflow: Math.max(0, de.scrollWidth - innerWidth), culprits: wide};
}"""

# 텍스트 대비: 캔버스 없이 DOM 만 계산한다. 색은 실제 계산값, 배경은 가장 가까운 불투명 조상.
CONTRAST_JS = """() => {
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
  let min = 99, worst = '', n = 0, below45 = 0, below30 = 0;
  const lows = [];
  const w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  let t;
  while ((t = w.nextNode())) {
    const text = (t.textContent || '').trim();
    if (!text) continue;
    const el = t.parentElement;
    if (!el || el.closest('pre,code,svg,script,style,textarea')) continue;
    const cs = getComputedStyle(el);
    if (cs.visibility === 'hidden' || cs.display === 'none' || Number(cs.opacity) < 0.05) continue;
    const fg = parse(cs.color);
    if (!fg || fg.a < 0.05) continue;
    const r = el.getBoundingClientRect();
    if (r.width < 2 || r.height < 2) continue;
    const px = parseFloat(cs.fontSize) || 16;
    const bold = (parseInt(cs.fontWeight) || 400) >= 700;
    const large = px >= 24 || (bold && px >= 18.66);
    const v = ratio(fg, bgOf(el));
    n++;
    if (v < min) { min = v; worst = text.slice(0, 40); }
    if (v < 4.5) below45++;
    if (v < 3.0) below30++;
    if (lows.length < 6 && v < (large ? 4.5 : 4.5) && v >= 0) {
      lows.push({text: text.slice(0, 40), ratio: Math.round(v * 100) / 100,
                 px: Math.round(px), large: large});
    }
  }
  lows.sort((a, b) => a.ratio - b.ratio);
  return {nodes: n, min: min === 99 ? null : Math.round(min * 100) / 100, worst: worst,
          below45: below45, below30: below30, lows: lows.slice(0, 5)};
}"""

TOUCH_JS = """() => {
  const els = [...document.querySelectorAll(
    'a,button,input,select,textarea,summary,[role=button],[role=link],[role=tab],[onclick]')];
  const out = [];
  for (const el of els) {
    const cs = getComputedStyle(el);
    if (cs.visibility === 'hidden' || cs.display === 'none' || Number(cs.opacity) < 0.05) continue;
    const r = el.getBoundingClientRect();
    if (r.width < 1 || r.height < 1) continue;
    // 문장 속 인라인 링크는 WCAG 2.5.8 예외
    if (el.tagName === 'A' && el.closest('p,li,span,label,td') && cs.display.startsWith('inline')) continue;
    if (r.width >= 44 && r.height >= 44) continue;
    const label = String(el.getAttribute('aria-label') || el.innerText || el.value || el.tagName)
                    .replace(/\\s+/g, ' ').trim().slice(0, 40);
    const visibleNow = r.top < innerHeight + 8 && r.bottom > -8 && r.left < innerWidth + 8 && r.right > -8;
    out.push({tag: el.tagName.toLowerCase(), label: label,
              w: Math.round(r.width), h: Math.round(r.height), visible_now: visibleNow,
              id: (el.id || '').slice(0, 30), cls: String(el.className || '').slice(0, 40)});
  }
  out.sort((a, b) => (a.w * a.h) - (b.w * b.h));
  const first = out.filter(o => o.visible_now);
  return {count: out.length, in_viewport: first.length, smallest: first.slice(0, 8)};
}"""

VITALS_INIT = """
window.__v = {cls: 0, lcp: 0, fcp: 0};
try { new PerformanceObserver(l => { for (const e of l.getEntries())
    if (!e.hadRecentInput) window.__v.cls += e.value; })
  .observe({type: 'layout-shift', buffered: true}); } catch (e) {}
try { new PerformanceObserver(l => { const es = l.getEntries(); if (es.length)
    window.__v.lcp = es[es.length - 1].startTime; })
  .observe({type: 'largest-contentful-paint', buffered: true}); } catch (e) {}
try { new PerformanceObserver(l => { for (const e of l.getEntries())
    if (e.name === 'first-contentful-paint') window.__v.fcp = e.startTime; })
  .observe({type: 'paint', buffered: true}); } catch (e) {}
"""


def _playwright():
    from playwright.sync_api import sync_playwright
    return sync_playwright


def new_context(browser, viewport_tag: str):
    vp = VIEWPORTS[viewport_tag]
    kw = {"viewport": vp["size"], "locale": "ko-KR", "ignore_https_errors": True}
    if vp["mobile"]:
        kw.update({"is_mobile": True, "has_touch": True, "device_scale_factor": 2,
                   "user_agent": MOBILE_UA})
    return browser.new_context(**kw)


def visit(browser, label: str, path: str, viewport_tag: str, screenshot: Path | None = None,
          settle_ms: int = 2200) -> dict:
    """한 페이지를 한 뷰포트로 열고 사람이 보는 것만 기록한다."""
    ctx = new_context(browser, viewport_tag)
    page = ctx.new_page()
    errors: list[str] = []
    page.on("console", lambda m: errors.append(m.text[:160])
            if m.type == "error" and "Failed to load resource" not in m.text else None)
    page.on("pageerror", lambda e: errors.append("pageerror: " + str(e)[:160]))
    info: dict = {"label": label, "path": path, "viewport": viewport_tag, "url": BASE + path}
    try:
        t0 = time.monotonic()
        resp = page.goto(info["url"], wait_until="domcontentloaded", timeout=45000)
        info["dcl_ms"] = int((time.monotonic() - t0) * 1000)
        page.wait_for_timeout(settle_ms if not VIEWPORTS[viewport_tag]["mobile"] else settle_ms + 300)
        info["status"] = resp.status if resp else 0
        info["total_ms"] = int((time.monotonic() - t0) * 1000)
        info["title"] = page.title()
        nav = page.evaluate("""() => { const n = performance.getEntriesByType('navigation')[0];
          return n ? {ttfb: Math.round(n.responseStart), dcl: Math.round(n.domContentLoadedEventEnd),
                      load: Math.round(n.loadEventEnd)} : {}; }""")
        info["nav"] = nav
        info["load_ms"] = (nav or {}).get("load") or info["dcl_ms"]
        body = page.inner_text("body")
        info["body_chars"] = len(body)
        info["marker"] = MARKERS.get(label, "")
        if label in ("home", "chat") and "Kortix" in body:
            info["marker"] = "Kortix"
        info["marker_found"] = (info["marker"] in body) if info["marker"] else None
        info["overflow"] = page.evaluate(OVERFLOW_JS)
        if screenshot:
            screenshot.parent.mkdir(parents=True, exist_ok=True)
            page.screenshot(path=str(screenshot))
            info["shot"] = screenshot.name
    except Exception as exc:  # noqa: BLE001 - 깨진 페이지도 결론의 일부
        info["error"] = f"{type(exc).__name__}: {str(exc)[:200]}"
    info["console_errors"] = sorted(set(errors))[:10]
    ctx.close()
    return info


def page_visit_findings(label: str, info: dict, viewport_tag: str) -> list:
    out = []
    if info.get("error"):
        out.append(finding("ui", f"{label} ({viewport_tag}) 열기 실패", info["error"],
                           "페이지 응답·프로세스 상태를 확인", "error"))
        return out
    if info.get("status", 0) >= 400 or not info.get("status"):
        out.append(finding("ui", f"{label} HTTP {info.get('status')}",
                           f"{info['path']} -> {info.get('status')}", "서버 라우트 복구", "error"))
    if info.get("marker") and info.get("marker_found") is False:
        out.append(finding("ui", f"{label} 표식 문구 없음",
                           f"'{info['marker']}' 가 본문에 없음", "렌더 결과·문구 확인", "warn"))
    if (info.get("load_ms") or 0) > TOTAL_BUDGET_MS:
        out.append(finding("perf", f"{label} 로드 {info['load_ms']}ms",
                           f"{TOTAL_BUDGET_MS}ms 예산 초과", "초기 번들·API 지연 확인", "warn"))
    if info.get("console_errors"):
        out.append(finding("ui", f"{label} 콘솔 오류 {len(info['console_errors'])}건",
                           "; ".join(info["console_errors"][:3]), "JS 예외 제거", "warn"))
    return out


# ────────────────────────────── 샤드 ──────────────────────────────
def shard_ui(shard: str, page_path: str, viewport_tag: str) -> dict:
    label = next((lb for lb, p in PAGES if p == page_path), page_path)
    shot = OUT / "shots" / f"{shard}.png"
    try:
        sync_playwright = _playwright()
    except Exception as exc:  # noqa: BLE001
        return emit(shard, "ui", False, {}, [], note=f"playwright 없음: {exc}")
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(args=["--no-sandbox"])
            info = visit(browser, label, page_path, viewport_tag, screenshot=shot)
            browser.close()
    except Exception as exc:  # noqa: BLE001
        return emit(shard, "ui", False, {}, [], note=f"브라우저 실행 실패: {type(exc).__name__}: {exc}")
    ov = info.get("overflow") or {}
    nav = info.get("nav") or {}
    metrics = {
        "url": info["url"], "status": info.get("status"),
        "dcl_ms": info.get("dcl_ms"), "load_ms": info.get("load_ms"),
        "ttfb_ms": nav.get("ttfb"), "dom_content_loaded_ms": nav.get("dcl"),
        "title": (info.get("title") or "")[:80], "body_chars": info.get("body_chars"),
        "marker": f"{info.get('marker')}={'found' if info.get('marker_found') else 'missing'}",
        "h_overflow_px": ov.get("overflow"), "console_errors": len(info.get("console_errors") or []),
        "screenshot": info.get("shot", "-"),
    }
    findings = page_visit_findings(label, info, viewport_tag)
    if (ov.get("overflow") or 0) > 0:
        findings.append(finding("a11y", f"{label} 가로 넘침 {ov['overflow']}px",
                                f"{viewport_tag}: {ov.get('culprits')}",
                                "넘치는 요소 max-width·overflow 정리", "warn"))
    return emit(shard, "ui", not info.get("error"), metrics, findings)


def shard_contrast(shard: str) -> dict:
    try:
        sync_playwright = _playwright()
        rows, findings = [], []
        with sync_playwright() as pw:
            browser = pw.chromium.launch(args=["--no-sandbox"])
            for label, path in PAGES:
                for tag in ("desktop", "mobile"):
                    ctx = new_context(browser, tag)
                    page = ctx.new_page()
                    status = 0
                    try:
                        resp = page.goto(BASE + path, wait_until="domcontentloaded", timeout=45000)
                        status = resp.status if resp is not None else 0
                        page.wait_for_timeout(2200)
                        res = page.evaluate(CONTRAST_JS)
                    except Exception as exc:  # noqa: BLE001
                        res = {"error": f"{type(exc).__name__}: {str(exc)[:120]}"}
                    ctx.close()
                    rows.append({"page": label, "viewport": tag, "status": status,
                                 "nodes": res.get("nodes"), "min": res.get("min"),
                                 "weakest_text": res.get("worst"),
                                 "below_aa": res.get("below45"), "below_3": res.get("below30"),
                                 "error": res.get("error", "")})
                    if res.get("error"):
                        findings.append(finding("a11y", f"{label} ({tag}) 대비 측정 실패",
                                                res["error"], "페이지 응답 확인", "error"))
                    elif status >= 400 or status == 0:
                        # 401 같은 오류·인증 응답은 빈 본문(텍스트 0개)이라 대비를 잴 수 없다.
                        # 다른 샤드처럼 '나쁜 측정값'으로 findings에 남기고 잡은 초록으로 둔다.
                        findings.append(finding(
                            "a11y", f"{label} ({tag}) HTTP {status} — 대비 측정 불가",
                            f"{path} → HTTP {status}, 본문 텍스트 {res.get('nodes') or 0}개",
                            "공개 응답·인증 상태 확인", "error"))
                    elif res.get("min") is None:
                        findings.append(finding(
                            "a11y", f"{label} ({tag}) 본문 텍스트 없음 — 대비 측정 불가",
                            f"{path} → HTTP {status}, 본문 텍스트 {res.get('nodes') or 0}개",
                            "렌더 결과·본문 확인", "warn"))
                    elif res["min"] < CONTRAST_LARGE:
                        findings.append(finding(
                            "a11y", f"{label} ({tag}) 텍스트 대비 {res['min']}:1",
                            f"가장 약한 텍스트 '{res.get('worst')}' — AA(4.5:1) 미달 {res.get('below45')}개",
                            "보조 텍스트 색을 밝게(예: 4.6:1 이상)", "error"))
                    elif res["min"] < CONTRAST_AA:
                        findings.append(finding(
                            "a11y", f"{label} ({tag}) 텍스트 대비 {res['min']}:1",
                            f"'{res.get('worst')}' 가 AA(4.5:1) 미달, 본문 {res.get('below45')}개",
                            "보조 텍스트 색 대비 상향", "warn"))
            browser.close()
    except Exception as exc:  # noqa: BLE001
        return emit(shard, "contrast", False, {}, [], note=f"브라우저 실패: {exc}")
    mins = [r["min"] for r in rows if r.get("min") is not None]
    evaluated = sum(1 for r in rows if not r.get("error"))
    metrics = {"pages": len(rows), "measured": len(mins), "evaluated": evaluated,
               "min_contrast": min(mins) if mins else None,
               "median_contrast": round(statistics.median(mins), 2) if mins else None,
               "combos_below_aa": sum(1 for r in rows if (r.get("min") or 99) < CONTRAST_AA),
               "detail": "; ".join(f"{r['page']}/{r['viewport']}={r['min']}" for r in rows)}
    # ok = 측정을 했는가. 페이지가 읽혀 대비 함수가 돌았으면(내용이 401·빈 본문이어도)
    # 값은 findings의 몫이고, 평가된 페이지가 하나도 없을 때만 빨간불이다.
    return emit(shard, "contrast", evaluated > 0, metrics, findings)


def shard_touch(shard: str) -> dict:
    try:
        sync_playwright = _playwright()
        rows, findings = [], []
        with sync_playwright() as pw:
            browser = pw.chromium.launch(args=["--no-sandbox"])
            for label, path in PAGES:
                ctx = new_context(browser, "mobile")
                page = ctx.new_page()
                try:
                    page.goto(BASE + path, wait_until="domcontentloaded", timeout=45000)
                    page.wait_for_timeout(2500)
                    res = page.evaluate(TOUCH_JS)
                except Exception as exc:  # noqa: BLE001
                    res = {"error": f"{type(exc).__name__}: {str(exc)[:120]}"}
                ctx.close()
                rows.append({"page": label, "count": res.get("in_viewport"),
                             "total": res.get("count"), "smallest": res.get("smallest"),
                             "error": res.get("error", "")})
                if res.get("error"):
                    findings.append(finding("a11y", f"{label} 터치타깃 측정 실패",
                                            res["error"], "페이지 응답 확인", "error"))
                elif res.get("in_viewport"):
                    small = res.get("smallest") or []
                    top = ", ".join(f"{s['tag']} '{s['label']}' {s['w']}x{s['h']}"
                                    for s in small[:3])
                    findings.append(finding(
                        "a11y", f"{label} 첫 화면 터치타깃 {res['in_viewport']}개가 44px 미만",
                        top + f" (페이지 전체 {res.get('count')}개)",
                        "버튼·아이콘 최소 44x44 (padding 포함)", "warn"))
            browser.close()
    except Exception as exc:  # noqa: BLE001
        return emit(shard, "touch", False, {}, [], note=f"브라우저 실패: {exc}")
    total = sum((r.get("count") or 0) for r in rows)
    all_total = sum((r.get("total") or 0) for r in rows)
    metrics = {"pages": len(rows), "under_44px_in_viewport": total,
               "under_44px_page_total": all_total,
               "per_page": "; ".join(f"{r['page']}={r.get('count')}/{r.get('total')}" for r in rows)}
    return emit(shard, "touch", bool(rows), metrics, findings)


def shard_hscroll(shard: str, viewport_tag: str) -> dict:
    try:
        sync_playwright = _playwright()
        rows, findings = [], []
        with sync_playwright() as pw:
            browser = pw.chromium.launch(args=["--no-sandbox"])
            for label, path in PAGES:
                ctx = new_context(browser, viewport_tag)
                page = ctx.new_page()
                try:
                    page.goto(BASE + path, wait_until="domcontentloaded", timeout=45000)
                    page.wait_for_timeout(2200)
                    res = page.evaluate(OVERFLOW_JS)
                except Exception as exc:  # noqa: BLE001
                    res = {"error": f"{type(exc).__name__}: {str(exc)[:120]}"}
                ctx.close()
                rows.append({"page": label, "overflow_px": res.get("overflow"),
                             "scroll_width": res.get("scrollWidth"),
                             "inner_width": res.get("innerWidth"),
                             "culprits": res.get("culprits"), "error": res.get("error", "")})
                if res.get("error"):
                    findings.append(finding("a11y", f"{label} 넘침 측정 실패", res["error"],
                                            "페이지 응답 확인", "error"))
                elif (res.get("overflow") or 0) > 0:
                    findings.append(finding("a11y", f"{label} 가로 넘침 {res['overflow']}px",
                                            f"{viewport_tag}: {res.get('culprits')}",
                                            "해당 요소 max-width:100% / overflow-x 정리", "warn"))
            browser.close()
    except Exception as exc:  # noqa: BLE001
        return emit(shard, "hscroll", False, {}, [], note=f"브라우저 실패: {exc}")
    worst = max((r.get("overflow_px") or 0) for r in rows) if rows else 0
    metrics = {"viewport": viewport_tag, "pages": len(rows), "worst_overflow_px": worst,
               "per_page": "; ".join(f"{r['page']}={r.get('overflow_px')}" for r in rows)}
    return emit(shard, "hscroll", bool(rows), metrics, findings)


def curl_phases(url: str, n: int = 5) -> list:
    fmt = ("%{http_code} %{time_namelookup} %{time_connect} %{time_appconnect} "
           "%{time_starttransfer} %{time_total}")
    samples = []
    for i in range(n):
        if i:
            time.sleep(0.4)  # space the samples out, but don't wait after the last one
        try:
            proc = subprocess.run(["curl", "-sS", "-o", "/dev/null", "-m", "25", "-w", fmt, url],
                                  check=False, capture_output=True, text=True, timeout=40)
            parts = proc.stdout.split()
            if proc.returncode == 0 and len(parts) == 6:
                samples.append({"code": parts[0], **{k: round(float(v) * 1000)
                                                     for k, v in zip(("dns", "connect", "tls",
                                                                      "ttfb", "total"), parts[1:], strict=True)}})
            else:
                samples.append({"code": "ERR", "error": (proc.stderr or "curl failed")[:120]})
        except Exception as exc:  # noqa: BLE001
            samples.append({"code": "ERR", "error": f"{type(exc).__name__}: {exc}"[:120]})
    return samples


def shard_ttfb(shard: str) -> dict:
    rows, findings = [], []
    for name, path, _kind, _expect in PROBES:
        samples = curl_phases(BASE + path)
        codes = [s["code"] for s in samples]
        good = [s for s in samples if s["code"] != "ERR"]
        row = {"name": name, "path": path, "codes": codes, "up": sum(c.startswith(("2", "3")) for c in codes)}
        if good:
            row["ttfb_ms_median"] = round(statistics.median(s["ttfb"] for s in good))
            row["total_ms_median"] = round(statistics.median(s["total"] for s in good))
            row["tls_ms_median"] = round(statistics.median(s["tls"] for s in good))
        rows.append(row)
        if row["up"] == 0:
            findings.append(finding("perf", f"{name} 무응답", f"{path}: {codes}",
                                    "서버·엣지 상태 확인", "error"))
        elif row["up"] < len(codes):
            findings.append(finding("perf", f"{name} 간헐 실패",
                                    f"{path}: {codes}", "5xx·타임아웃 원인 확인", "warn"))
        elif row.get("ttfb_ms_median", 0) > TTFB_BUDGET_MS:
            findings.append(finding("perf", f"{name} TTFB {row['ttfb_ms_median']}ms",
                                    f"{TTFB_BUDGET_MS}ms 예산 초과", "서버 응답 캐시·쿼리 확인", "warn"))
    ups = sum(r["up"] for r in rows)
    tt = [r["ttfb_ms_median"] for r in rows if r.get("ttfb_ms_median") is not None]
    metrics = {"endpoints": len(rows), "up_of": f"{ups}/{sum(len(r['codes']) for r in rows)}",
               "vantage": "github-runner",
               "ttfb_median_ms": round(statistics.median(tt)) if tt else None,
               "ttfb_max_ms": max(tt) if tt else None,
               "detail": "; ".join(f"{r['name']}={r.get('ttfb_ms_median')}ms" for r in rows)}
    return emit(shard, "ttfb", bool(rows), metrics, findings)


def shard_vitals(shard: str) -> dict:
    try:
        sync_playwright = _playwright()
        rows, findings = [], []
        with sync_playwright() as pw:
            browser = pw.chromium.launch(args=["--no-sandbox"])
            for label, path in PAGES:
                for tag in ("desktop", "mobile"):
                    ctx = new_context(browser, tag)
                    page = ctx.new_page()
                    page.add_init_script(VITALS_INIT)
                    try:
                        page.goto(BASE + path, wait_until="load", timeout=45000)
                        page.wait_for_timeout(3000)
                        v = page.evaluate("""() => ({...window.__v,
                          ttfb: (performance.getEntriesByType('navigation')[0] || {}).responseStart || 0})""")
                    except Exception as exc:  # noqa: BLE001
                        v = {"error": f"{type(exc).__name__}: {str(exc)[:120]}"}
                    ctx.close()
                    rows.append({"page": label, "viewport": tag,
                                 "fcp_ms": round(v.get("fcp") or 0), "lcp_ms": round(v.get("lcp") or 0),
                                 "cls": round(v.get("cls") or 0, 3), "ttfb_ms": round(v.get("ttfb") or 0),
                                 "error": v.get("error", "")})
                    if v.get("error"):
                        findings.append(finding("perf", f"{label} ({tag}) 바이탈 측정 실패",
                                                v["error"], "페이지 응답 확인", "error"))
                        continue
                    if (v.get("cls") or 0) > CLS_BUDGET:
                        findings.append(finding("perf", f"{label} ({tag}) CLS {round(v.get('cls'), 3)}",
                                                f"예산 {CLS_BUDGET} 초과 — 레이아웃 흔들림",
                                                "이미지·폰트 크기 예약, 조건부 렌더 위치 고정", "warn"))
                    if (v.get("fcp") or 0) > FCP_BUDGET_MS:
                        findings.append(finding("perf", f"{label} ({tag}) FCP {round(v.get('fcp'))}ms",
                                                f"예산 {FCP_BUDGET_MS}ms 초과", "크리티컬 CSS·폰트 축소", "warn"))
                    if (v.get("lcp") or 0) > LCP_BUDGET_MS:
                        findings.append(finding("perf", f"{label} ({tag}) LCP {round(v.get('lcp'))}ms",
                                                f"예산 {LCP_BUDGET_MS}ms 초과", "최대 요소 지연 로딩·경량화", "warn"))
            browser.close()
    except Exception as exc:  # noqa: BLE001
        return emit(shard, "vitals", False, {}, [], note=f"브라우저 실패: {exc}")
    def med(key: str):
        vals = [r[key] for r in rows if not r.get("error")]
        return round(statistics.median(vals), 3) if vals else None
    metrics = {"pages": len(rows), "fcp_median_ms": med("fcp_ms"), "lcp_median_ms": med("lcp_ms"),
               "cls_median": med("cls"), "cls_max": max((r["cls"] for r in rows), default=None),
               "detail": "; ".join(f"{r['page']}/{r['viewport']} cls={r['cls']} fcp={r['fcp_ms']}"
                                   for r in rows)}
    return emit(shard, "vitals", bool(rows), metrics, findings)


def shard_ruff(shard: str) -> dict:
    def run(cmd):
        try:
            p = subprocess.run(cmd, cwd=str(ROOT), check=False, capture_output=True, text=True, timeout=300)
            return p.returncode, (p.stdout + p.stderr)
        except Exception as exc:  # noqa: BLE001
            return 127, f"{type(exc).__name__}: {exc}"
    ruff = [sys.executable, "-m", "ruff"]
    hard_rc, hard_out = run(ruff + ["check", "--isolated", "--select", "E9,F63,F7,F82",
                                   "--output-format", "concise", "scripts", "tests"])
    _full_rc, full_out = run(ruff + ["check", "--isolated", "--output-format", "concise",
                                    "scripts", "tests"])
    stat_rc, stat_out = run(ruff + ["check", "--isolated", "--statistics", "scripts", "tests"])
    syntax_bad = []
    for d in ("scripts", "tests"):
        for path in sorted((ROOT / d).rglob("*.py")):
            try:
                compile(path.read_text(errors="replace"), str(path), "exec")
            except SyntaxError as exc:
                syntax_bad.append(f"{path.relative_to(ROOT)}:{exc.lineno}: {exc.msg}")
    findings = []
    hard_lines = [ln for ln in hard_out.splitlines() if ln.strip()
                  and not ln.startswith(("Found", "help", "All checks passed"))]
    if hard_lines or hard_rc not in (0, 1):
        findings.append(finding("quality", f"ruff 하드오류 {len(hard_lines)}건",
                                "; ".join(hard_lines[:6]) or hard_out[:300],
                                "E9/F63/F7/F82 (문법·미정의 이름) 먼저 제거", "error"))
    if syntax_bad:
        findings.append(finding("quality", f"구문 오류 {len(syntax_bad)}건", "; ".join(syntax_bad[:6]),
                                "컴파일 실패 모듈 수정", "error"))
    style_count = 0
    counts = re.search(r"Found (\d+) error", full_out)
    if counts:
        style_count = int(counts.group(1))
    metrics = {"hard_errors": len(hard_lines), "syntax_errors": len(syntax_bad),
               "style_advisories": style_count,
               "top_rules": " ".join(stat_out.split()[:12]) if stat_rc == 0 else "-"}
    # ok = 측정을 했는가. 하드오류는 findings(error)로 남기고 잡 상태는 초록으로 둔다.
    rc_measured = stat_rc in (0, 1) or hard_rc in (0, 1)
    return emit(shard, "ruff", rc_measured, metrics, findings)


_PYTEST_COUNT = re.compile(r"\b(\d+) (passed|failed|errors?)\b")
_PYTEST_FINAL = re.compile(r"\b\d+ (passed|failed|errors?|skipped|deselected|xfailed|xpassed)\b.* in [\d.]+s")


def pytest_counts(out: str) -> dict:
    """passed/failed/errors from pytest's final summary line only.

    Failing tests print their own source and assertion text above the summary, and this
    repository's tests are full of strings like "3 passed" or "1 error". Reading the first
    match anywhere in the output therefore misreports the run; only the last line that
    looks like the summary ("... in 1.23s") counts.
    """
    counts = {"passed": 0, "failed": 0, "errors": 0}
    lines = (out or "").splitlines()
    summary = next((line for line in reversed(lines) if _PYTEST_FINAL.search(line)), "")
    for number, word in _PYTEST_COUNT.findall(summary):
        counts["errors" if word.startswith("error") else word] += int(number)
    return counts


def shard_pytest(shard: str) -> dict:
    env = {**os.environ, "PYTHONPATH": str(ROOT / "scripts")}
    env.pop("SHARD_TARGETS", None)
    try:
        p = subprocess.run([sys.executable, "-m", "pytest", "-q", "tests/",
                            "--ignore=tests/test_e2e.py", "-p", "no:cacheprovider"],
                           cwd=str(ROOT), check=False, capture_output=True, text=True, timeout=600, env=env)
        out = p.stdout + p.stderr
        rc = p.returncode
    except Exception as exc:  # noqa: BLE001
        out, rc = f"{type(exc).__name__}: {exc}", 127
    counts = pytest_counts(out)
    passed, failed, errors = counts["passed"], counts["failed"], counts["errors"]
    tail = "\n".join(out.strip().splitlines()[-12:])
    findings = []
    if rc != 0:
        findings.append(finding("quality", f"pytest 실패 {failed}건·오류 {errors}건",
                                tail[:600], "깨진 테스트/모듈 복구", "error"))
    metrics = {"passed": passed, "failed": failed, "errors": errors, "rc": rc,
               "tail": tail[-300:]}
    measured = rc in (0, 1)  # 0=통과, 1=실패(측정은 됨), 그 외=실행 실패
    return emit(shard, "pytest", measured, metrics, findings)


SECRET_PATTERNS = [
    ("github-pat", re.compile(r"github_pat_[A-Za-z0-9_]{20,}")),
    ("github-token", re.compile(r"gh[pousr]_[A-Za-z0-9]{30,}")),
    ("openai-key", re.compile(r"sk-[A-Za-z0-9]{24,}")),
    ("aws-key", re.compile(r"AKIA[0-9A-Z]{16}")),
    ("google-key", re.compile(r"AIza[0-9A-Za-z_\-]{35}")),
    ("slack-token", re.compile(r"xox[baprs]-[A-Za-z0-9-]{10,}")),
    ("private-key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("jwt", re.compile(r"eyJ[A-Za-z0-9_\-]{8,}\.eyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}")),
    ("generic-assignment", re.compile(
        r"(?i)\b(api[_-]?key|apikey|secret|password|passwd|token)\b\s*[:=]\s*['\"][A-Za-z0-9_\-/+]{20,}['\"]")),
]
SECRET_ALLOW = ("${{", "example", "placeholder", "xxxxxxxx", "your_", "***", "<", "REDACTED", "redacted")


def mask(value: str) -> str:
    v = value.strip()
    return (v[:4] + "…" + f"({len(v)}자)") if len(v) > 8 else "…"


_PEM_BODY_RUN = re.compile(r"[A-Za-z0-9+/=]{40,}")


def _pem_header_only(lines: list, index: int, end: int) -> bool:
    """True when a PEM header line has no key body behind it.

    A test fixture or a doc that merely *mentions* `-----BEGIN ... PRIVATE KEY-----` is not a
    leaked key. A real key has a base64 body: on the same line (escaped one-line form) or on
    one of the next four lines (encrypted keys put `Proc-Type`/`DEK-Info` lines first).
    """
    if _PEM_BODY_RUN.search(lines[index][end:]):
        return False
    body_chars = 0
    for follow in lines[index + 1:index + 5]:
        text = follow.strip()
        if text.startswith("-----END"):
            break
        if _PEM_BODY_RUN.fullmatch(text):
            return False
        # Keys wrapped into short base64 lines still count as a body once
        # consecutive lines add up; a lone short word after a fixture does not.
        if re.fullmatch(r"[A-Za-z0-9+/=]{8,}", text):
            body_chars += len(text)
            if body_chars >= 40:
                return False
        elif text and ":" not in text:
            body_chars = 0
    return True


def shard_secrets(shard: str) -> dict:
    try:
        listed = subprocess.run(["git", "ls-files", "-z"], cwd=str(ROOT),
                                check=False, capture_output=True, text=True, timeout=120)
        files = [f for f in listed.stdout.split("\0") if f]
    except Exception as exc:  # noqa: BLE001
        return emit(shard, "secrets", False, {}, [], note=f"git ls-files 실패: {exc}")
    skip_ext = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".pdf", ".zip", ".gz",
                ".woff", ".woff2", ".ttf", ".mp4", ".mp3", ".lock"}
    hits, scanned = [], 0
    risky_paths = []
    for rel in files:
        path = ROOT / rel
        if not path.is_file() or path.stat().st_size > 2_000_000:
            continue
        if path.suffix.lower() in skip_ext:
            continue
        if path.name in (".env", ".env.local", "id_rsa") or path.suffix == ".pem":
            risky_paths.append(rel)
        try:
            text = path.read_text(errors="replace")
        except Exception:  # noqa: BLE001
            print(f"[warn] unreadable file: {rel}")
            continue
        scanned += 1
        lines = text.splitlines()
        for lineno, line in enumerate(lines, 1):
            if any(tok in line for tok in SECRET_ALLOW):
                continue
            for name, pat in SECRET_PATTERNS:
                m = pat.search(line)
                if m:
                    if name == "private-key" and _pem_header_only(lines, lineno - 1, m.end()):
                        continue  # header fixture/mention without a key body: not a secret
                    hits.append({"file": rel, "line": lineno, "rule": name,
                                 "masked": mask(m.group(0))})
    findings = []
    hard = [h for h in hits if h["rule"] != "generic-assignment"]
    soft = [h for h in hits if h["rule"] == "generic-assignment"]
    if hard:
        findings.append(finding("quality", f"비밀값 의심 {len(hard)}건",
                                "; ".join(f"{h['file']}:{h['line']} {h['rule']} {h['masked']}"
                                          for h in hard[:6]),
                                "즉시 폐기·회전하고 코드에서 제거", "error"))
    if soft:
        findings.append(finding("quality", f"비밀 대입 의심 {len(soft)}건",
                                "; ".join(f"{h['file']}:{h['line']} {h['masked']}" for h in soft[:6]),
                                "문서용 예시인지 확인", "warn"))
    if risky_paths:
        findings.append(finding("quality", "비밀 파일 추적됨", ", ".join(risky_paths[:5]),
                                "gitignore + 히스토리 정리", "error"))
    workflow_secret_refs = 0
    for rel in files:
        if rel.startswith(".github/workflows/"):
            try:
                workflow_secret_refs += len(re.findall(r"secrets\.[A-Z_]+",
                                                       (ROOT / rel).read_text(errors="replace")))
            except Exception:  # noqa: BLE001
                print(f"[warn] unreadable workflow: {rel}")
    metrics = {"files_scanned": scanned, "findings": len(hits), "hard": len(hard),
               "soft": len(soft), "risky_paths": len(risky_paths),
               "credit_card_regex": "not checked", "secret_refs_in_workflows": workflow_secret_refs}
    return emit(shard, "secrets", True, metrics, findings)


INTEL_QUERIES = {
    "ai": [
        ("에이전트 프레임워크", "topic:llm-agents stars:>500 pushed:>{recent}"),
        ("MCP 서버", "\"MCP server\" in:description stars:>300 pushed:>{recent}"),
        ("브라우저 자동화 에이전트", "topic:browser-automation stars:>800 pushed:>{recent}"),
        ("RAG·지식검색", "topic:retrieval-augmented-generation stars:>400 pushed:>{recent}"),
        ("추론 런타임", "\"vllm\" in:name,description stars:>2000 pushed:>{recent}"),
    ],
    "ui": [
        ("디자인 시스템", "topic:design-system stars:>800 pushed:>{recent}"),
        ("접근성 툴킷", "topic:accessibility stars:>400 pushed:>{recent}"),
        ("컴포넌트 라이브러리", "\"component library\" in:description stars:>1500 pushed:>{recent}"),
        ("대시보드 UI", "topic:dashboard stars:>1500 pushed:>{recent}"),
        ("모바일 레이아웃 패턴", "topic:responsive stars:>500 pushed:>{recent}"),
    ],
}


def gh_search(query: str, per_page: int = 8) -> dict:
    """GitHub 공개 검색 API. 토큰이 거부되면 익명(분당 10회)으로 한 번 더 시도한다."""
    url = ("https://api.github.com/search/repositories?q=" + urllib.parse.quote(query)
           + f"&sort=stars&order=desc&per_page={per_page}")
    headers = {"Accept": "application/vnd.github+json", "User-Agent": UA,
               "X-GitHub-Api-Version": "2022-11-28"}
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or ""
    attempts = [{"Authorization": "Bearer " + token}] if token else []
    attempts.append({})
    last: dict = {"ok": False, "status": 0, "error": "no attempt"}
    for extra in attempts:
        req = urllib.request.Request(url, headers={**headers, **extra})
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                return {"ok": True, "status": resp.status, "auth": bool(extra),
                        "data": json.loads(resp.read(2_000_000))}
        except urllib.error.HTTPError as exc:
            detail = ""
            try:
                detail = exc.read(300).decode("utf-8", "replace")
            except Exception:  # noqa: BLE001
                detail = "response body unavailable"
            last = {"ok": False, "status": exc.code,
                    "error": f"HTTP {exc.code} " + " ".join(detail.split())[:120]}
            if exc.code not in (401, 403):
                break
        except Exception as exc:  # noqa: BLE001
            last = {"ok": False, "status": 0, "error": f"{type(exc).__name__}: {exc}"}
            break
    return last


def intel_items(data) -> list:
    """검색 응답에서 쓸 수 있는 저장소 항목만 고른다. 응답이 dict 가 아니거나 항목의 이름·주소가
    빠졌으면 버리고, 숫자·날짜·주제가 null 이면 0·빈 값으로 채워 정렬·비교가 죽지 않게 한다."""
    raw = data.get("items") if isinstance(data, dict) else None
    out = []
    for it in raw if isinstance(raw, list) else []:
        if not (isinstance(it, dict) and isinstance(it.get("full_name"), str) and it["full_name"]
                and isinstance(it.get("html_url"), str)):
            continue
        fixed = dict(it)
        for key in ("stargazers_count", "forks_count"):
            value = it.get(key)
            fixed[key] = value if isinstance(value, int) and not isinstance(value, bool) else 0
        fixed["pushed_at"] = it["pushed_at"] if isinstance(it.get("pushed_at"), str) else ""
        fixed["topics"] = [t for t in it["topics"] if isinstance(t, str)] if isinstance(it.get("topics"), list) else []
        fixed["license"] = it["license"] if isinstance(it.get("license"), dict) else None
        fixed["description"] = it["description"] if isinstance(it.get("description"), str) else ""
        out.append(fixed)
    return out


def shard_intel(shard: str, topic: str) -> dict:
    recent = time.strftime("%Y-%m-%d", time.gmtime(time.time() - 120 * 86400))
    rows, errors = [], []
    buckets = {}
    for label, query in INTEL_QUERIES.get(topic, []):
        res = gh_search(query.format(recent=recent))
        if not res["ok"]:
            errors.append(f"{label}: {res.get('error')}")
            time.sleep(7 if res.get("status") == 403 else 2)
            continue
        items = intel_items(res.get("data"))
        for it in items:
            full = it["full_name"]
            cur = buckets.setdefault(full, {
                "repo": full, "url": it["html_url"], "stars": it["stargazers_count"],
                "forks": it["forks_count"], "pushed_at": it["pushed_at"],
                "topics": it.get("topics") or [], "license": (it.get("license") or {}).get("spdx_id"),
                "description": (it.get("description") or "")[:160], "queries": []})
            cur["queries"].append(label)
        rows.append({"label": label, "query": query.format(recent=recent),
                     "returned": len(items), "top": [i["full_name"] for i in items[:3]]})
        time.sleep(1.2)
    repos = sorted(buckets.values(), key=lambda r: -r["stars"])
    topic_freq: dict[str, int] = {}
    for r in repos:
        for t in r["topics"]:
            topic_freq[t] = topic_freq.get(t, 0) + 1
    active = [r for r in repos if r["pushed_at"] >= recent]
    lic = {}
    for r in repos:
        lic[r["license"] or "none"] = lic.get(r["license"] or "none", 0) + 1
    stamp = time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime())
    md = [f"# 스웜 인텔 · {topic}", "", f"- 수집 {stamp} · 질의 {len(rows)}개 · 저장소 {len(repos)}곳",
          f"- 120일 내 푸시: {len(active)}/{len(repos)}", ""]
    md += ["| 저장소 | ★ | 최근 푸시 | 라이선스 | 무엇 |", "|---|---|---|---|---|"]
    for r in repos[:15]:
        md.append(f"| [{r['repo']}]({r['url']}) | {r['stars']:,} | {r['pushed_at'][:10]} | "
                  f"{r['license'] or '-'} | {r['description'][:70]} |")
    md += ["", "## 자주 겹친 주제", ""]
    md += [f"- {t}: {c}곳" for t, c in sorted(topic_freq.items(), key=lambda kv: -kv[1])[:12]]
    md += ["", "## 라이선스 분포", ""] + [f"- {k}: {v}곳" for k, v in sorted(lic.items(), key=lambda kv: -kv[1])]
    md += ["", "## 질의별 결과", ""] + [f"- {r['label']} (`{r['query']}`): {r['returned']}곳 — "
                                        f"{', '.join(r['top'])}" for r in rows]
    if errors:
        md += ["", "## 실패한 질의", ""] + [f"- {e}" for e in errors]
    (OUT / f"intel-{topic}.md").write_text("\n".join(md) + "\n")
    (OUT / f"intel-{topic}.json").write_text(json.dumps(
        {"topic": topic, "collected": stamp, "queries": rows, "repos": repos,
         "topic_freq": topic_freq, "licenses": lic, "errors": errors},
        ensure_ascii=False, indent=1))
    findings = []
    if errors and len(errors) == len(INTEL_QUERIES.get(topic, [])):
        findings.append(finding("intel", "GitHub 검색 전부 실패", "; ".join(errors[:3]),
                                "토큰·레이트리밋 확인", "error"))
    metrics = {"topic": topic, "queries": len(rows), "repos": len(repos),
               "active_120d": len(active), "top": ", ".join(r["repo"] for r in repos[:5]),
               "errors": len(errors)}
    return emit(shard, "intel", bool(repos), metrics, findings)


def shard_probe(shard: str) -> dict:
    rows, findings = [], []
    for name, path, kind, expect in PROBES:
        url = BASE + path
        req = urllib.request.Request(url, headers={"User-Agent": UA,
                                                   "Accept": "application/json, text/html, */*"})
        t0 = time.monotonic()
        status, body, err = 0, "", ""
        try:
            with urllib.request.urlopen(req, timeout=25) as resp:
                status = resp.status
                body = resp.read(300_000).decode("utf-8", "replace")
        except urllib.error.HTTPError as exc:
            status, err = exc.code, f"HTTP {exc.code}"
        except Exception as exc:  # noqa: BLE001
            err = f"{type(exc).__name__}: {str(exc)[:120]}"
        ms = int((time.monotonic() - t0) * 1000)
        shape_ok = True
        keys = []
        if kind == "json" and status and status < 400:
            try:
                parsed = json.loads(body)
                keys = sorted(parsed)[:8] if isinstance(parsed, dict) else ["<array>"]
            except Exception:  # noqa: BLE001
                shape_ok = False
        if name == "home" and "Kortix" in body:
            expect = "Kortix"
        if expect:
            shape_ok = shape_ok and expect in body
        ok = bool(status) and status < 400 and shape_ok
        rows.append({"name": name, "path": path, "status": status, "ms": ms, "ok": ok,
                     "expect": expect, "json_keys": keys, "error": err})
        if not ok:
            findings.append(finding("probe", f"{name} 실패 (HTTP {status})",
                                    f"{path} {err or ('형식 불일치' if not shape_ok else '')}".strip(),
                                    "엔드포인트 복구·응답 형식 확인",
                                    "error" if not status or status >= 500 else "warn"))
        elif ms > TOTAL_BUDGET_MS:
            findings.append(finding("perf", f"{name} {ms}ms", f"{TOTAL_BUDGET_MS}ms 예산 초과",
                                    "캐시·쿼리 확인", "warn"))
    up = [r for r in rows if r["ok"]]
    lats = sorted(r["ms"] for r in up)
    metrics = {"endpoints": len(rows), "up": f"{len(up)}/{len(rows)}",
               "latency_min_ms": lats[0] if lats else None,
               "latency_median_ms": round(statistics.median(lats)) if lats else None,
               "latency_max_ms": lats[-1] if lats else None,
               "detail": "; ".join(f"{r['name']}={r['status']}/{r['ms']}ms" for r in rows)}
    return emit(shard, "probe", bool(rows), metrics, findings)


SHARD_RUNNERS = {
    "ui": lambda a: shard_ui(a.shard, a.page, a.viewport if a.viewport in VIEWPORTS else "desktop"),
    "contrast": lambda a: shard_contrast(a.shard),
    "touch": lambda a: shard_touch(a.shard),
    "hscroll": lambda a: shard_hscroll(a.shard, a.viewport if a.viewport in VIEWPORTS else "desktop"),
    "ttfb": lambda a: shard_ttfb(a.shard),
    "vitals": lambda a: shard_vitals(a.shard),
    "ruff": lambda a: shard_ruff(a.shard),
    "pytest": lambda a: shard_pytest(a.shard),
    "secrets": lambda a: shard_secrets(a.shard),
    "intel": lambda a: shard_intel(a.shard, a.topic),
    "probe": lambda a: shard_probe(a.shard),
}


# ────────────────────────────── 계획 ──────────────────────────────
def plan_shards(lanes: str, matrix_path: Path) -> int:
    """샤드 정의를 읽어 matrix 를 만든다. lanes 가 있으면 그 이름만 남긴다.
    동시 잡 한도(무료 20)를 넘지 않도록 스스로 막는다."""
    try:
        data = json.loads(matrix_path.read_text())
        shards = data.get("shards") if isinstance(data, dict) else data
    except Exception as exc:  # noqa: BLE001
        print(f"matrix 파일을 읽을 수 없습니다: {matrix_path} ({exc})")
        return 1
    # 키가 빠진 항목 하나가 매트릭스 잡 전체를 KeyError 로 죽이면 샤드 20개가 통째로 멈춘다.
    if not isinstance(shards, list) or not all(
        isinstance(s, dict) and isinstance(s.get("shard"), str) and isinstance(s.get("kind"), str)
        for s in shards
    ):
        print(f"matrix 형식이 잘못되었습니다: {matrix_path} (각 항목에 shard·kind 문자열이 필요합니다)")
        return 1
    lanes_list = [x.strip() for x in re.split(r"[,\s]+", lanes or "") if x.strip()]
    if lanes_list:
        picked = [s for s in shards
                  if any(lane.lower() in s["shard"].lower() or lane.lower() == s["kind"]
                         for lane in lanes_list)]
    else:
        picked = list(shards)
    unknown = [s["kind"] for s in picked if s["kind"] not in SHARD_RUNNERS]
    if unknown:
        print(f"알 수 없는 샤드 종류: {sorted(set(unknown))}")
        return 1
    if len(picked) > 20:
        picked = picked[:20]
    matrix = {"include": picked}
    lines = ["matrix=" + json.dumps(matrix, ensure_ascii=False), f"count={len(picked)}",
             "names=" + ",".join(s["shard"] for s in picked)]
    output = os.environ.get("GITHUB_OUTPUT")
    if not output:  # Actions 밖(로컬 점검)에서는 KeyError 대신 계획만 보여 준다
        print("\n".join(lines))
    else:
        try:
            with open(output, "a") as fh:
                fh.write("\n".join(lines) + "\n")
        except OSError as exc:
            print(f"GITHUB_OUTPUT 에 쓸 수 없습니다: {output} ({exc})")
            return 1
    print(f"{len(picked)}개 샤드: " + ", ".join(s["shard"] for s in picked))
    return 0 if picked else 1


# ────────────────────────────── 집계 ──────────────────────────────
ACTION_KIND = {
    "ui": "ui_polish", "a11y": "ui_polish", "perf": "stability_perf_audit",
    "probe": "fleet_deep_check", "quality": "gate_report", "intel": "gate_report",
}


# 샤드 실패 원인 분류 (집계 요약용). 우선순위: selector → timeout → network → other.
# "Timeout ... waiting for locator" 처럼 셀렉터 때문에 생긴 타임아웃은 selector 로 센다.
FAILURE_CAUSES = ("timeout", "network", "selector", "other")
FAILURE_LABELS = {"timeout": "타임아웃", "network": "네트워크", "selector": "셀렉터 불일치", "other": "기타"}
_SELECTOR_HINTS = ("waiting for selector", "waiting for locator", "strict mode violation", "no node found",
                   "element not found", "locator(", "selector", "셀렉터", "마커 없음", "marker")
_TIMEOUT_HINTS = ("timeout", "timed out", "time out", "deadline exceeded", "시간 초과", "타임아웃")
_NETWORK_HINTS = ("net::", "err_", "connection", "econn", "dns", "name or service not known",
                  "name resolution", "unreachable", "urlopen error", "ssl", "certificate",
                  "http 502", "http 503", "http 504", "네트워크", "연결 실패")


def failure_text(rec: dict) -> str:
    """샤드 결과 한 장에서 실패 원인을 읽을 만한 문자열을 모은다. 값이 비거나 형식이 달라도 죽지 않는다."""
    parts = [str(rec.get("note") or "")]
    for f in rec.get("findings") or []:
        if isinstance(f, dict):
            parts.append(str(f.get("item") or ""))
            parts.append(str(f.get("detail") or ""))
    metrics = rec.get("metrics")
    if isinstance(metrics, dict):
        for k in ("error", "reason", "status"):
            if metrics.get(k) is not None:
                parts.append(str(metrics[k]))
    return " ".join(parts).lower()


def classify_failure(rec: dict) -> str:
    """측정 못 한 샤드(ok=False)의 원인을 timeout/network/selector/other 중 하나로 분류한다."""
    text = failure_text(rec if isinstance(rec, dict) else {})
    if any(h in text for h in _SELECTOR_HINTS):
        return "selector"
    if any(h in text for h in _TIMEOUT_HINTS):
        return "timeout"
    if any(h in text for h in _NETWORK_HINTS):
        return "network"
    return "other"


def summarize_failures(shards: list) -> dict:
    """{원인: [샤드 이름...]} — 원인 4종 키는 항상 있고, ok=False 샤드만 센다."""
    out: dict[str, list] = {c: [] for c in FAILURE_CAUSES}
    for rec in shards:
        if isinstance(rec, dict) and not rec.get("ok"):
            out[classify_failure(rec)].append(str(rec.get("shard") or "?"))
    return out


def load_shards(artifacts: Path, skipped: list | None = None) -> list:
    """아티팩트와 OUT 에서 샤드 한 장씩 읽는다.

    JSON 이 깨졌거나 최상위가 객체가 아니면 그 파일만 건너뛰고 계속 읽는다.
    `skipped` 를 주면 건너뜀 사유를 그 리스트에 쌓아 집계 리포트에 남긴다.
    """
    out = []
    skipped = skipped if isinstance(skipped, list) else []
    try:
        paths = list(artifacts.rglob("shard-*.json")) if artifacts.exists() else []
    except OSError:  # 내려받은 아티팩트가 손상된 경우
        paths = []
    try:
        paths += list(OUT.glob("shard-*.json"))
    except OSError:
        pass
    seen: dict[str, Path] = {}
    for p in sorted(paths):
        try:
            rec = json.loads(p.read_text())
        except Exception as exc:  # noqa: BLE001 - 깨진 파일 하나가 집계를 막지 않는다
            skipped.append({"file": p.name, "reason": f"unreadable ({type(exc).__name__})"})
            continue
        if not isinstance(rec, dict):
            skipped.append({"file": p.name, "reason": f"not a JSON object ({type(rec).__name__})"})
            continue
        key = record_name(rec)
        key = p.stem if key == "?" else key
        if key in seen:
            # 같은 파일을 두 번 본 경우(OUT_DIR 와 ARTIFACTS_DIR 가 같다)는 조용히 넘긴다
            try:
                same_file = seen[key].resolve() == p.resolve()
            except OSError:
                same_file = False
            if not same_file:
                skipped.append({"file": p.name, "reason": f"duplicate shard '{key}'"})
            continue
        seen[key] = p
        out.append(rec)
    return out


def shard_kind_counts(shards: list) -> dict:
    """샤드 종류별 개수. 비dict·kind 누락 레코드는 unknown으로 세고 예외 없음."""
    counts: dict[str, int] = {}
    for rec in shards if isinstance(shards, (list, tuple)) else []:
        kind = rec.get("kind") if isinstance(rec, dict) else None
        kind = kind.strip() if isinstance(kind, str) and kind.strip() else "unknown"
        counts[kind] = counts.get(kind, 0) + 1
    return dict(sorted(counts.items()))


def failed_shard_names(shards: list) -> list:
    """실패 샤드 이름 목록(정렬·중복 제거). 비dict·이름 없는 레코드는 건너뜀."""
    names = {
        rec["shard"] for rec in (shards or [])
        if isinstance(rec, dict) and not rec.get("ok")
        and isinstance(rec.get("shard"), str) and rec["shard"].strip()
    }
    return sorted(names)


def shard_names_sorted(shards: list) -> list:
    """Sorted unique shard names; safe on empty/malformed records."""
    if not isinstance(shards, (list, tuple)):
        return []
    names = set()
    for rec in shards:
        if not isinstance(rec, dict):
            continue
        name = rec.get("shard")
        if isinstance(name, str) and name.strip():
            names.add(name.strip())
    return sorted(names)


def duplicate_shard_names(shards: list) -> list:
    """샤드 이름이 두 번 이상 나온 경우만 정렬해 반환. 깨진 레코드는 무시."""
    seen: set = set()
    dup: set = set()
    for rec in shards or []:
        if not isinstance(rec, dict):
            continue
        name = rec.get("shard")
        if not isinstance(name, str) or not name.strip():
            continue
        if name in seen:
            dup.add(name)
        seen.add(name)
    return sorted(dup)


def error_area_counts(shards: list) -> dict:
    """Count error-severity findings by area; safe on malformed records.

    Pure helper: no I/O, input is not mutated. Non-dict shards/findings and
    non-list ``findings`` are skipped; a missing/blank/non-str area is
    bucketed as ``"unknown"``. Keys are returned in sorted order so callers
    get deterministic output regardless of shard order.
    """
    counts: dict[str, int] = {}
    for rec in shards or []:
        if not isinstance(rec, dict):
            continue
        findings = rec.get("findings")
        if not isinstance(findings, list):
            continue
        for item in findings:
            if not isinstance(item, dict) or item.get("severity") != "error":
                continue
            area = item.get("area")
            key = area.strip() if isinstance(area, str) and area.strip() else "unknown"
            counts[key] = counts.get(key, 0) + 1
    return {key: counts[key] for key in sorted(counts)}


def ok_shard_names(shards: list) -> list:
    """Sorted unique names of shards that measured successfully.

    Pure helper: malformed records (non-dict, missing/blank/non-str
    ``shard``, falsy ``ok``) are skipped instead of raising.
    """
    names = {
        rec["shard"].strip()
        for rec in (shards or [])
        if isinstance(rec, dict)
        and rec.get("ok")
        and isinstance(rec.get("shard"), str)
        and rec["shard"].strip()
    }
    return sorted(names)


def shards_with_error_findings(shards: list) -> list:
    """오류(error) 발견이 1건 이상 있는 샤드 이름 목록(중복 제거, 입력 순서 유지).

    비 dict 레코드·비 list findings·이름 없는 레코드는 건너뛴다. 예외 없음.
    """
    names: list = []
    for rec in shards or []:
        if not isinstance(rec, dict):
            continue
        name = rec.get("shard")
        findings = rec.get("findings")
        if not isinstance(name, str) or not name or name in names:
            continue
        if not isinstance(findings, list):
            continue
        if any(isinstance(f, dict) and f.get("severity") == "error" for f in findings):
            names.append(name)
    return names


def build_ops(shards: list) -> dict:
    by_kind: dict[str, list] = {}
    for rec in shards:
        for f in record_findings(rec):
            if severity_of(f) != "error":
                continue
            if f.get("area") == "quality" and "비밀" in str(f.get("item", "")):
                continue  # 비밀값은 자동 큐에 넣지 않는다 (사람이 회전해야 함)
            by_kind.setdefault(ACTION_KIND.get(f.get("area", ""), "gate_report"), []).append(f)
    actions = []
    for kind, items in by_kind.items():
        title_bits = ", ".join(sorted({str(i.get("item", "")).split(" ")[0] for i in items})[:4])
        prompt = ("병렬 스웜(20샤드)이 실측으로 잡은 결함입니다. 기존 동작·디자인 토대는 유지하고 "
                  "고친 뒤 마틸다 100점 게이트를 통과시켜 주세요. 변경은 /ext-mcp patch 규칙을 따릅니다.\n\n"
                  + "\n".join(f"- {i.get('item', '')}: {i.get('detail', '')}"
                              + (f" → {i.get('fix')}" if i.get("fix") else "")
                              for i in items[:8]))
        actions.append({"kind": kind, "title": f"[스웜] {title_bits} — 결함 {len(items)}건 정리",
                        "prompt": prompt, "severity": "error", "source": "cockroach-swarm",
                        "items": items[:8]})
    return {"version": 1, "source": "cockroach-swarm",
            "generated": now(), "shards": len(shards),
            "findings": sum(len(record_findings(s)) for s in shards),
            "actions": actions}


def aggregate(artifacts: Path, publish: bool) -> int:
    skipped: list = []
    shards = load_shards(artifacts, skipped)
    if not shards:
        print("샤드 결과가 없습니다 — 집계할 것이 없습니다.")
        return 1
    errors = [(record_name(s), f) for s in shards for f in record_findings(s)
              if severity_of(f) == "error"]
    warns = [(record_name(s), f) for s in shards for f in record_findings(s)
             if severity_of(f) == "warn"]
    bad_recs = [s for s in shards if not s.get("ok")]
    bad_shards = [record_name(s) for s in bad_recs]
    ok_count = len(shards) - len(bad_shards)
    per_kind: dict[str, list] = {}
    for s in shards:
        kind = s.get("kind") if isinstance(s.get("kind"), str) and s.get("kind") else "?"
        per_kind.setdefault(kind, []).append(record_name(s))

    stamp = time.strftime("%Y%m%d-%H%M", time.gmtime())
    human = time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime())

    lines = [f"# 🪳 병렬 스웜 보고 — {human}", "",
             f"- 샤드 **{ok_count}/{len(shards)}** 측정 완료 · 결함 오류 **{len(errors)}** / 경고 **{len(warns)}**",
             "- 종류: " + ", ".join(f"{k} {len(v)}" for k, v in sorted(per_kind.items())), "",
             "| 샤드 | 종류 | 결과 | 핵심 측정 | 오류 | 경고 |", "|---|---|---|---|---|---|"]
    for s in sorted(shards, key=lambda x: (str(x.get("kind", "")), record_name(x))):
        fs = record_findings(s)
        metric = record_metrics(s)
        head = next((f"{k}={v}" for k, v in metric.items()
                     if k in ("up_of", "up", "min_contrast", "worst_overflow_px",
                              "hard_errors", "hard", "passed", "ttfb_median_ms", "cls_max",
                              "under_44px_in_viewport", "repos", "load_ms", "status",
                              "latency_median_ms", "findings", "endpoints")), "")
        lines.append(f"| `{record_name(s)}` | {s.get('kind')} | "
                     f"{'✅' if s.get('ok') else '⛔'} | {head} | "
                     f"{sum(1 for f in fs if severity_of(f) == 'error')} | "
                     f"{sum(1 for f in fs if severity_of(f) == 'warn')} |")
    if errors:
        lines += ["", "## 오류", ""] + [f"- `{shard}` · {f.get('item', '')} — {f.get('detail', '')}"
                                        for shard, f in errors[:20]]
    if warns:
        lines += ["", "## 경고", ""] + [f"- `{shard}` · {f.get('item', '')} — {f.get('detail', '')}"
                                       for shard, f in warns[:20]]
    if skipped:
        lines += ["", f"## 건너뛴 아티팩트 {len(skipped)}장", ""] + [
            f"- `{s.get('file')}` — {s.get('reason')}" for s in skipped[:10]]

    failure_causes = summarize_failures(shards)
    failure_doc = failure_latest = None
    if bad_shards:
        cause_rows = [f"| {FAILURE_LABELS[cause]} | {len(failure_causes[cause])} | "
                      + (", ".join(f"`{n}`" for n in failure_causes[cause]) or "-") + " |"
                      for cause in FAILURE_CAUSES]
        # 실패한 샤드마다 원인과 첫 근거 한 줄. 다음 AI가 같은 실패를 반복하지 않도록.
        evidence_rows = []
        for rec in bad_recs:
            first = next((str(f.get("item") or f.get("detail") or "")
                          for f in record_findings(rec)), "")
            hint = str(rec.get("note") or first or "").replace("\n", " ")[:120]
            evidence_rows.append(f"| `{record_name(rec)}` | {FAILURE_LABELS[classify_failure(rec)]} | {hint} |")
        lines += ["", "## 실패 원인 분류", "", "| 원인 | 샤드 수 | 샤드 |", "|---|---|---|"] + cause_rows
        failure_doc = ROOT / "docs" / "swarm-intel" / "failures" / f"{stamp}.md"
        failure_latest = ROOT / "docs" / "swarm-intel" / "failures" / "latest.md"
        failure_text_md = "\n".join(
            [f"# 스웜 실패 원인 분류 — {human}", "",
             f"- 측정 못 한 샤드 **{len(bad_shards)}/{len(shards)}**", "",
             "| 원인 | 샤드 수 | 샤드 |", "|---|---|---|"] + cause_rows
            + ["", "| 샤드 | 원인 | 근거 |", "|---|---|---|"] + evidence_rows) + "\n"
        failure_doc.parent.mkdir(parents=True, exist_ok=True)
        failure_doc.write_text(failure_text_md)
        failure_latest.write_text(failure_text_md)

    # 인텔 병합 → docs/swarm-intel/
    intel_files = sorted(artifacts.rglob("intel-*.md")) if artifacts.exists() else []
    intel_files += sorted(OUT.glob("intel-*.md"))
    intel_doc = ROOT / "docs" / "swarm-intel" / f"{stamp}.md"
    intel_doc_latest = ROOT / "docs" / "swarm-intel" / "latest.md"
    if intel_files:
        body = [f"# 스웜 인텔 모음 — {human}", ""]
        for p in intel_files:
            body.append(p.read_text().rstrip())
            body.append("")
        text = "\n".join(body) + "\n"
        intel_doc.parent.mkdir(parents=True, exist_ok=True)
        intel_doc.write_text(text)
        intel_doc_latest.write_text(text)

    ops = build_ops(shards)
    ops_doc = None
    if ops["actions"]:
        ops_doc = ROOT / "govern" / "ops-requests" / f"{stamp}.json"
        ops_doc.parent.mkdir(parents=True, exist_ok=True)
        ops_doc.write_text(json.dumps(ops, ensure_ascii=False, indent=1))
        lines += ["", "## 개선 큐로 보낸 항목", ""]
        lines += [f"- `{a['kind']}` — {a['title']}" for a in ops["actions"]]

    report = {"generated": human, "shards": len(shards), "ok": ok_count,
              "failed_shards": bad_shards, "failure_causes": failure_causes,
              "errors": len(errors), "warnings": len(warns),
              "skipped_artifacts": skipped,
              "kinds": {k: len(v) for k, v in per_kind.items()},
              "ops_actions": [a["kind"] for a in ops["actions"]],
              "detail": [{"shard": record_name(s), "kind": s.get("kind"), "ok": bool(s.get("ok")),
                          "metrics": record_metrics(s), "findings": record_findings(s)}
                         for s in shards]}
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "swarm-summary.json").write_text(json.dumps(report, ensure_ascii=False, indent=1))
    md = "\n".join(lines) + "\n"
    (OUT / "swarm-report.md").write_text(md)
    step = os.environ.get("GITHUB_STEP_SUMMARY")
    if step:
        with open(step, "a") as fh:
            fh.write(md)
    print(md)

    if not publish:
        print("publish=false — PR을 만들지 않습니다.")
        return 0
    if not (intel_files or ops["actions"] or failure_doc):
        print("게시할 변경이 없습니다 (인텔 없음·개선 큐 없음·실패 샤드 없음).")
        return 0

    def run(cmd: list) -> dict:
        try:
            p = subprocess.run(cmd, cwd=str(ROOT), check=False, capture_output=True, text=True, timeout=300)
        except (OSError, subprocess.SubprocessError) as exc:  # gh/git 없음·타임아웃도 실패 rc 로 돌려준다
            return {"rc": 127, "out": f"{type(exc).__name__}: {exc}"[-1500:]}
        return {"rc": p.returncode, "out": (p.stdout + p.stderr)[-1500:]}

    label = os.environ.get("PR_LABEL", "auto-govern")
    if run(["gh", "label", "create", label, "--color", "1D76DB", "--force",
            "--description", "스웜·자동 에이전트가 검증 후 올린 PR"])["rc"] != 0:
        print("label create 실패 — 라벨 없이 진행")
    open_prs = run(["gh", "pr", "list", "--state", "open", "--label", label,
                    "--json", "headRefName", "--jq", ".[].headRefName"])
    if open_prs["rc"] == 0 and open_prs["out"].strip():
        print(f"이미 열린 `{label}` PR이 있어 게시를 건너뜁니다: {open_prs['out'].strip()[:200]}")
        return 0

    branch = f"swarm/{stamp}"
    files = [str(p.relative_to(ROOT)) for p in (intel_doc, ops_doc, failure_doc, failure_latest)
             if p and p.exists()]
    for cmd in (["git", "config", "user.name", "hark-cockroach-swarm"],
                ["git", "config", "user.email", "swarm@users.noreply.github.com"],
                ["git", "checkout", "-b", branch]):
        r = run(cmd)
        if r["rc"] != 0:
            print(f"{' '.join(cmd)} 실패: {r['out'][-300:]}")
            return 1
    for cmd in (["git", "add", "--"] + files,
                ["git", "commit", "-m",
                 f"swarm: {len(shards)}샤드 실측 — 오류 {len(errors)}건, 개선 큐 {len(ops['actions'])}건"],
                ["git", "push", "-u", "origin", branch]):
        r = run(cmd)
        if r["rc"] != 0:
            print(f"{' '.join(cmd[:2])} 실패: {r['out'][-400:]}")
            return 1
    body = [f"## 🪳 병렬 스웜 집계 — {human}", "",
            f"- 샤드 {len(shards)}개 동시 측정 · 측정 완료 {ok_count} · 결함 오류 {len(errors)} / 경고 {len(warns)}",
            f"- 공개 표면: {BASE} (읽기 전용 GET·스크린샷만)", ""]
    if ops["actions"]:
        body += ["### 개선 큐 (`govern/ops-requests/` → governor_sync)", ""]
        body += [f"- `{a['kind']}` — {a['title']}" for a in ops["actions"]] + [""]
    if errors:
        body += ["### 오류 상세", ""] + [f"- `{shard}` {f.get('item', '')} — {f.get('detail', '')}"
                                        for shard, f in errors[:10]] + [""]
    if intel_files:
        body += ["### 인텔", "", f"- `{intel_doc.relative_to(ROOT)}` · `docs/swarm-intel/latest.md`", ""]
    body += ["_4시간마다 도는 `cockroach-swarm.yml` 이 만들었습니다. 비밀값은 담지 않습니다._"]
    (OUT / "swarm-pr-body.md").write_text("\n".join(body) + "\n")
    pr = run(["gh", "pr", "create", "--base", "main", "--head", branch,
              "--title", f"swarm: {len(shards)}병렬 실측 — 오류 {len(errors)}건 · 큐 {len(ops['actions'])}건",
              "--body-file", str(OUT / "swarm-pr-body.md"), "--label", label])
    url = next((ln.strip() for ln in pr["out"].splitlines() if "https://github.com/" in ln), "")
    print(f"PR: {url or pr['out'][-400:]}")
    return 0


# ────────────────────────────── CLI ──────────────────────────────
def main() -> int:
    ap = argparse.ArgumentParser(description="🪳 병렬 스웜 샤드 러너")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("shard", help="샤드 하나 실행")
    s.add_argument("--shard", required=True)
    s.add_argument("--kind", required=True, choices=sorted(SHARD_RUNNERS))
    s.add_argument("--page", default="/")
    s.add_argument("--viewport", default="desktop", choices=["desktop", "mobile", "both"])
    s.add_argument("--topic", default="ai", choices=sorted(INTEL_QUERIES))
    a = sub.add_parser("aggregate", help="20장 집계 → 요약·인텔·개선 큐")
    a.add_argument("--artifacts", default="artifacts")
    a.add_argument("--publish", default=os.environ.get("PUBLISH", "true"))
    p = sub.add_parser("plan", help="샤드 정의 → matrix (GITHUB_OUTPUT)")
    p.add_argument("--lanes", default="")
    p.add_argument("--matrix", default=".github/ci/swarm-matrix.json")
    args = ap.parse_args()
    if args.cmd == "plan":
        return plan_shards(args.lanes, Path(args.matrix))
    if args.cmd == "shard":
        try:
            rec = SHARD_RUNNERS[args.kind](args)
        except Exception as exc:  # noqa: BLE001 - 샤드가 죽어도 집계가 읽을 결론 한 장은 남긴다
            rec = emit(args.shard, args.kind, False, {}, [],
                       note=f"shard crashed: {type(exc).__name__}: {exc}"[:300])
        # 측정을 못 한 샤드만 빨간불. 나쁜 값은 findings 로 남고 집계가 판단한다.
        return 0 if rec.get("ok") else 1
    publish = str(args.publish).strip().lower() not in ("false", "0", "no", "")
    return aggregate(Path(args.artifacts), publish)


def finding_severity_counts(shards: list) -> dict:
    """샤드 findings의 severity별 개수(error/warn/other). 깨진 레코드는 건너뛴다."""
    counts = {"error": 0, "warn": 0, "other": 0}
    for rec in shards if isinstance(shards, (list, tuple)) else []:
        if not isinstance(rec, dict):
            continue
        findings = rec.get("findings")
        for item in findings if isinstance(findings, (list, tuple)) else []:
            if not isinstance(item, dict):
                continue
            severity = item.get("severity")
            counts[severity if severity in ("error", "warn") else "other"] += 1
    return counts


if __name__ == "__main__":
    sys.exit(main())


def shard_ok_ratio(shards) -> float:
    """샤드 목록에서 ok=True 비율(0.0~1.0)을 반환한다. 빈 목록·비정상 항목은 0으로 센다."""
    items = list(shards) if isinstance(shards, (list, tuple)) else []
    if not items:
        return 0.0
    ok = sum(1 for item in items if isinstance(item, dict) and item.get("ok") is True)
    return ok / len(items)


def count_shards_by_kind(shards) -> dict:
    """샤드 목록을 kind 별 개수로 센다. kind 없는 항목·비정상 항목은 'unknown' 으로 센다."""
    items = list(shards) if isinstance(shards, (list, tuple)) else []
    counts: dict = {}
    for item in items:
        kind = item.get("kind") if isinstance(item, dict) else None
        key = kind.strip() if isinstance(kind, str) and kind.strip() else "unknown"
        counts[key] = counts.get(key, 0) + 1
    return counts


def top_error_shards(shards, limit=3) -> list:
    """오류 finding 이 많은 샤드부터 최대 ``limit`` 개를 순위 목록으로 반환한다.

    각 항목은 ``{"shard": 이름, "errors": 오류 수, "warnings": 경고 수}`` 이며,
    오류 수 내림차순, 경고 수 내림차순, 이름 오름차순으로 정렬한다. 오류와
    경고가 모두 0인 샤드는 제외한다. ``shards`` 가 list/tuple 이 아니거나
    원소가 dict 가 아니면 무시하고, ``limit`` 이 양의 정수가 아니면
    (bool 포함) 빈 목록을 반환한다. 입력은 변경하지 않는다.
    """
    if isinstance(limit, bool) or not isinstance(limit, int) or limit <= 0:
        return []
    items = list(shards) if isinstance(shards, (list, tuple)) else []
    ranked = []
    for item in items:
        if not isinstance(item, dict):
            continue
        findings = record_findings(item)
        errors = sum(1 for f in findings if severity_of(f) == "error")
        warnings = sum(1 for f in findings if severity_of(f) == "warn")
        if errors == 0 and warnings == 0:
            continue
        ranked.append({"shard": record_name(item), "errors": errors, "warnings": warnings})
    ranked.sort(key=lambda row: (-row["errors"], -row["warnings"], row["shard"]))
    return ranked[:limit]
