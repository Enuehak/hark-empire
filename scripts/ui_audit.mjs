#!/usr/bin/env node
// jake-agent UI 감사 확장 (Playwright): 가로스크롤 0px, 터치 타깃 44px,
// 본문 대비 4.5:1, CLS, 콘솔 에러 0. 데스크톱 1440x900 + 모바일 390x844.
// 사용: node scripts/ui_audit.mjs <URL> [--screenshot-dir docs/ui-patches/shots]
// 종료 코드: 0=통과, 1=위반. 결과 JSON을 stdout에 낸다.
import { chromium } from "playwright";
import { mkdir } from "node:fs/promises";

const url = process.argv[2];
if (!url) { console.error("usage: ui_audit.mjs <URL>"); process.exit(2); }
const shotIdx = process.argv.indexOf("--screenshot-dir");
const shotDir = shotIdx >= 0 ? process.argv[shotIdx + 1] : null;
if (shotDir) await mkdir(shotDir, { recursive: true });

const VIEWPORTS = [
  { name: "desktop-1440x900", width: 1440, height: 900 },
  { name: "mobile-390x844", width: 390, height: 844, isMobile: true, hasTouch: true },
];

function auditInPage() {
  const lum = (rgb) => {
    const [r, g, b] = rgb.match(/\d+(\.\d+)?/g).slice(0, 3).map((v) => {
      const c = Number(v) / 255;
      return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
    });
    return 0.2126 * r + 0.7152 * g + 0.0722 * b;
  };
  const ratio = (a, b) => {
    const [hi, lo] = [lum(a), lum(b)].sort((x, y) => y - x);
    return (hi + 0.05) / (lo + 0.05);
  };
  const bgOf = (el) => {
    let n = el;
    while (n) {
      const bg = getComputedStyle(n).backgroundColor;
      if (bg && !bg.includes("rgba(0, 0, 0, 0)") && bg !== "transparent") return bg;
      n = n.parentElement;
    }
    return "rgb(255, 255, 255)";
  };
  const smallTargets = [];
  document.querySelectorAll("button, a, [role='button'], input, select, textarea").forEach((el) => {
    const r = el.getBoundingClientRect();
    if (r.width > 0 && r.height > 0 && (r.width < 44 || r.height < 44)) {
      smallTargets.push({
        tag: el.tagName.toLowerCase(),
        label: (el.getAttribute("aria-label") || el.textContent || "").trim().slice(0, 40),
        w: Math.round(r.width), h: Math.round(r.height),
      });
    }
  });
  const lowContrast = [];
  document.querySelectorAll("p, span, li, td, label, h1, h2, h3").forEach((el) => {
    if (!el.textContent?.trim() || el.children.length > 0) return;
    const cs = getComputedStyle(el);
    const r = ratio(cs.color, bgOf(el));
    if (r < 4.5) lowContrast.push({ text: el.textContent.trim().slice(0, 40), ratio: +r.toFixed(2) });
  });
  return {
    horizontalOverflowPx: Math.max(0, document.documentElement.scrollWidth - innerWidth),
    smallTargets: smallTargets.slice(0, 20),
    smallTargetCount: smallTargets.length,
    lowContrast: lowContrast.slice(0, 20),
    lowContrastCount: lowContrast.length,
    cls: window.__cls ?? null,
  };
}

const browser = await chromium.launch();
const results = [];
for (const vp of VIEWPORTS) {
  const page = await browser.newPage({ viewport: { width: vp.width, height: vp.height },
    isMobile: !!vp.isMobile, hasTouch: !!vp.hasTouch });
  const consoleErrors = [];
  page.on("console", (m) => { if (m.type() === "error") consoleErrors.push(m.text().slice(0, 200)); });
  page.on("pageerror", (e) => consoleErrors.push(String(e).slice(0, 200)));
  await page.addInitScript(() => {
    window.__cls = 0;
    new PerformanceObserver((list) => {
      for (const e of list.getEntries()) if (!e.hadRecentInput) window.__cls += e.value;
    }).observe({ type: "layout-shift", buffered: true });
  });
  await page.goto(url, { waitUntil: "networkidle", timeout: 60000 });
  await page.waitForTimeout(1000);
  const audit = await page.evaluate(auditInPage);
  if (shotDir) await page.screenshot({ path: `${shotDir}/${vp.name}.png`, fullPage: false });
  results.push({ viewport: vp.name, ...audit, consoleErrors });
  await page.close();
}
await browser.close();

const failed = results.some((r) =>
  r.horizontalOverflowPx > 0 || r.smallTargetCount > 0 ||
  r.lowContrastCount > 0 || r.consoleErrors.length > 0 || (r.cls ?? 0) > 0.1);
console.log(JSON.stringify({ url, gate: failed ? "fail" : "pass", results }, null, 1));
process.exit(failed ? 1 : 0);
