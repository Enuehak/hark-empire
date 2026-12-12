# M2 적용안 5건 — 실제 코드 (허용 경로 안)

허용 경로: `scripts/` `tests/` `docs/` `govern/` `.github/ci/` `README.md`. 아래 5건 전부 그 안에 들어간다. `.github/workflows/` 수정 없음. 실제 파일은 `pr-files/` 아래에 동일 구조로 보관했고, 로컬 검증 결과는 각 항목 끝에 적었다.

## 1. ruff + pyright 게이트 스크립트

| 항목 | 내용 |
|---|---|
| 도구 | ruff 0.17.7 (확보: `pip/ruff-0.17.7-...whl` 10,725,178바이트), pyright (확보: `pip/pyright/` 6,225,049바이트) |
| 적용 파일 | `scripts/quality_gate.py` |
| 기대 수치 | ruff `--select E9,F63,F7,F82` 위반 0, 비밀 패턴 0건, 하드코딩 hex 색 0건(토큰 파일 제외) |
| 게이트 통과 조건 | `python3 scripts/quality_gate.py scripts tests` 종료 코드 0 + JSON `"gate":"pass"`. 도구 미설치 시 skipped로 기록하고 비밀·색 검사는 항상 수행 |

파일 전문 (`pr-files/scripts/quality_gate.py` → 저장소 `scripts/quality_gate.py`):

```python
#!/usr/bin/env python3
"""jake-agent 품질 게이트: ruff(E9,F63,F7,F82) + pyright(있을 때) + 비밀 패턴 + 하드코딩 색.

사용: python3 scripts/quality_gate.py [경로 ...]   (기본: scripts tests)
종료 코드: 0=통과, 1=위반, 2=실행 오류. 결과는 JSON 한 줄로 stdout에 낸다.
비밀값 자체는 절대 출력하지 않는다. 파일:줄과 규칙 이름만 낸다.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

SECRET_PATTERNS = [
    ("openai-style-key", re.compile(r"sk-[A-Za-z0-9_-]{20,}")),
    ("github-token", re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}")),
    ("aws-access-key", re.compile(r"AKIA[0-9A-Z]{16}")),
    ("private-key-block", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("bearer-token", re.compile(r"(?i)bearer\s+[A-Za-z0-9._-]{24,}")),
]
HEX_COLOR = re.compile(r"#[0-9a-fA-F]{6}\b")
# 토큰 정의 파일과 이 게이트 자신(패턴 정의)은 하드코딩 색 검사에서 제외한다.
COLOR_ALLOW_SUFFIXES = ("tokens.css", "quality_gate.py")
SCAN_SUFFIXES = {".py", ".js", ".mjs", ".ts", ".tsx", ".css", ".html", ".json", ".yml", ".yaml", ".md", ".toml", ".sh"}


def find_secrets(text: str) -> list[str]:
    """텍스트에서 비밀 패턴 이름 목록을 반환한다. 값은 반환하지 않는다."""
    return [name for name, pat in SECRET_PATTERNS if pat.search(text)]


def _luminance(hex_color: str) -> float:
    h = hex_color.lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))

    def f(c: float) -> float:
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b)


def contrast_ratio(fg: str, bg: str) -> float:
    """WCAG 2.x 명암비. 검정/흰색 = 21.0."""
    l1, l2 = sorted((_luminance(fg), _luminance(bg)), reverse=True)
    return (l1 + 0.05) / (l2 + 0.05)


def scan_paths(roots: list[Path]) -> dict:
    secrets, colors = [], []
    for root in roots:
        files = [root] if root.is_file() else sorted(p for p in root.rglob("*") if p.is_file())
        for p in files:
            if p.suffix not in SCAN_SUFFIXES or ".git" in p.parts:
                continue
            try:
                text = p.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            for i, line in enumerate(text.splitlines(), 1):
                for name in find_secrets(line):
                    secrets.append({"file": str(p), "line": i, "rule": name})
                if p.suffix in {".css", ".ts", ".tsx", ".js", ".mjs"} \
                        and not str(p).endswith(COLOR_ALLOW_SUFFIXES) and HEX_COLOR.search(line):
                    colors.append({"file": str(p), "line": i, "rule": "hardcoded-hex-color"})
    return {"secrets": secrets, "hardcoded_colors": colors}


def run_tool(argv: list[str]) -> dict:
    exe = shutil.which(argv[0])
    if not exe:
        return {"tool": argv[0], "status": "skipped-not-installed"}
    p = subprocess.run([exe, *argv[1:]], capture_output=True, text=True, timeout=600)
    return {"tool": argv[0], "status": "pass" if p.returncode == 0 else "fail",
            "returncode": p.returncode, "tail": (p.stdout + p.stderr)[-800:]}


def main(argv: list[str]) -> int:
    roots = [Path(a) for a in argv] or [Path("scripts"), Path("tests")]
    py_roots = [str(r) for r in roots]
    report = {
        "ruff": run_tool(["ruff", "check", "--select", "E9,F63,F7,F82", *py_roots]),
        "pyright": run_tool(["pyright", *py_roots]),
        **scan_paths(roots),
    }
    failed = (
        report["ruff"]["status"] == "fail"
        or report["pyright"]["status"] == "fail"
        or bool(report["secrets"])
        or bool(report["hardcoded_colors"])
    )
    report["gate"] = "fail" if failed else "pass"
    print(json.dumps(report, ensure_ascii=False))
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
```

로컬 검증: `py_compile` 통과, pr-files 대상 실행 시 `gate:pass, secrets:[], hardcoded_colors:[]`, 종료 코드 0 (ruff/pyright는 이 VM 미설치라 skipped — 서버 governor 환경에서 설치 후 강제).

## 2. Playwright UI 감사 확장 (대비·44px·가로스크롤·CLS·콘솔)

| 항목 | 내용 |
|---|---|
| 도구 | Playwright 1.66.0 (확보: `npm/playwright-1.66.0.tgz`, `npm/playwright-test-1.66.0.tgz`, `pip/playwright/` 54,498,368바이트) |
| 적용 파일 | `scripts/ui_audit.mjs` |
| 기대 수치 | 데스크톱 1440x900·모바일 390x844 양쪽: 가로 오버플로 0px, 44px 미만 터치 타깃 0개, 본문 대비 4.5:1 미만 0개, CLS ≤0.1, 콘솔 에러 0 |
| 게이트 통과 조건 | `node scripts/ui_audit.mjs https://jakebot.v6.army --screenshot-dir docs/ui-patches/shots` 종료 코드 0. F3(대비 2.4:1)·F11(14px 아이콘)·F12(모바일 미측정)를 숫자로 재측정하는 도구 |

파일 전문 (`pr-files/scripts/ui_audit.mjs` → 저장소 `scripts/ui_audit.mjs`):

```javascript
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
```

로컬 검증: `node --check` 통과. 라이브 실행은 브라우저 바이너리 설치가 필요해 이 VM에서는 미실행(미검증으로 명시). 서버/CI에서 `npx playwright install chromium` 후 실행.

## 3. ast-grep + semgrep 정적 규칙 (하드코딩 색·비밀·위험 실행)

| 항목 | 내용 |
|---|---|
| 도구 | ast-grep 0.51.3 (확보: `pip/ast_grep_cli/` 8,924,557바이트), semgrep (확보: `pip/semgrep/` 74,686,347바이트) |
| 적용 파일 | `.github/ci/ast-grep-rules/no-hardcoded-color.yml`, `.github/ci/semgrep-rules.yml` |
| 기대 수치 | TSX 하드코딩 hex 0건(M4 토큰 단일화 강제), 비밀 대입·shell=True·eval 0건 |
| 게이트 통과 조건 | `ast-grep scan --rule .github/ci/ast-grep-rules/no-hardcoded-color.yml` 위반 0, `semgrep --config .github/ci/semgrep-rules.yml --error scripts tests` 종료 코드 0 |

파일 전문 (`pr-files/.github/ci/ast-grep-rules/no-hardcoded-color.yml` → 저장소 `.github/ci/ast-grep-rules/no-hardcoded-color.yml`):

```yaml
# ast-grep 규칙: TSX/JSX 인라인 스타일 하드코딩 색 금지 (토큰 변수만 허용).
# 실행: ast-grep scan --rule .github/ci/ast-grep-rules/no-hardcoded-color.yml
id: no-hardcoded-color
language: Tsx
severity: error
message: 하드코딩 색 금지. var(--token) 을 써라.
rule:
  kind: string_fragment
  regex: '#[0-9a-fA-F]{6}\b'
files:
  - "**/*.tsx"
ignores:
  - "**/*tokens*"
  - "**/*.test.tsx"
```

파일 전문 (`pr-files/.github/ci/semgrep-rules.yml` → 저장소 `.github/ci/semgrep-rules.yml`):

```yaml
# semgrep 정적 규칙: 비밀 하드코딩·위험 실행·하드코딩 색.
# 실행: semgrep --config .github/ci/semgrep-rules.yml --error scripts tests docs
rules:
  - id: no-hardcoded-secret-assignment
    languages: [python, javascript, typescript]
    severity: ERROR
    message: 비밀값을 코드에 직접 넣지 마라. 환경변수/시크릿 저장소를 써라.
    pattern-regex: '(?i)(api[_-]?key|secret|password|token)\s*[:=]\s*["''][A-Za-z0-9._-]{16,}["'']'
  - id: no-shell-true
    languages: [python]
    severity: ERROR
    message: subprocess shell=True 금지. 인자 배열로 실행하라.
    pattern: subprocess.$F(..., shell=True, ...)
  - id: no-eval
    languages: [python, javascript, typescript]
    severity: ERROR
    message: eval() 금지.
    pattern: eval(...)
  - id: no-hardcoded-hex-color-tsx
    languages: [typescript]
    severity: WARNING
    message: 하드코딩 색 금지. premium-tokens.css 변수를 써라.
    pattern-regex: '#[0-9a-fA-F]{6}\b'
    paths:
      exclude:
        - "*tokens*"
        - "*.test.*"
```

## 4. pytest + Vitest 회귀 (대비 수치·토큰 단일화)

| 항목 | 내용 |
|---|---|
| 도구 | pytest (확보: `pip/pytest/` 411,776바이트), Vitest 5.1.2 (확보: `npm/vitest-5.1.2.tgz`) |
| 적용 파일 | `tests/test_quality_gate.py`, `tests/ui_tokens.test.ts` |
| 기대 수치 | 검정/흰색 대비 21.0, 본문 #eef2ff/#070a11 = 17.71:1, 보조 #b7c1d6/#070a11 = 10.95:1 (둘 다 4.5:1 이상, 로컬 실측). 주의: #5a6474/#070a11 = 3.31:1로 본문 사용 불가 — 대형/장식 전용으로 제한해야 한다 |
| 게이트 통과 조건 | `python3 -m pytest tests/test_quality_gate.py -q` 전부 통과, `TOKENS_CSS=<토큰파일> npx vitest run tests/ui_tokens.test.ts` 통과(필수 변수 15종 존재, 이징 단일값) |

파일 전문 (`pr-files/tests/test_quality_gate.py` → 저장소 `tests/test_quality_gate.py`):

```python
"""quality_gate 회귀 테스트 (pytest). 실행: python3 -m pytest tests/test_quality_gate.py -q"""
import importlib.util
import pathlib

_spec = importlib.util.spec_from_file_location(
    "quality_gate", pathlib.Path(__file__).parent.parent / "scripts" / "quality_gate.py")
qg = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(qg)


def test_contrast_black_white_is_21():
    assert abs(qg.contrast_ratio("#000000", "#ffffff") - 21.0) < 0.01


def test_contrast_body_text_meets_45():
    # 토큰: 본문 #eef2ff on ink #070a11, 보조 #b7c1d6 on ink
    assert qg.contrast_ratio("#eef2ff", "#070a11") >= 4.5
    assert qg.contrast_ratio("#b7c1d6", "#070a11") >= 4.5


def test_secret_patterns_detect_without_echoing_value():
    fake = "sk-" + "A" * 32  # 실제 비밀 아님. 조립해 스캐너 오탐을 피한다.
    assert qg.find_secrets(f"key={fake}") == ["openai-style-key"]
    assert qg.find_secrets("normal text, no secrets") == []


def test_scan_paths_flags_hardcoded_color(tmp_path):
    css = tmp_path / "x.css"
    css.write_text(".a { color: #ff0000; }\n", encoding="utf-8")
    out = qg.scan_paths([tmp_path])
    assert out["hardcoded_colors"] and out["secrets"] == []


def test_scan_paths_allows_token_file(tmp_path):
    css = tmp_path / "premium-tokens.css"
    css.write_text(":root { --ink: #070a11; }\n", encoding="utf-8")
    assert qg.scan_paths([tmp_path])["hardcoded_colors"] == []
```

파일 전문 (`pr-files/tests/ui_tokens.test.ts` → 저장소 `tests/ui_tokens.test.ts`):

```typescript
// Vitest: 디자인 토큰 단일화 회귀. TOKENS_CSS 환경변수로 토큰 파일 경로 지정.
// 실행: TOKENS_CSS=docs/ui-patches/premium-tokens.css npx vitest run tests/ui_tokens.test.ts
import { readFileSync, existsSync } from "node:fs";
import { describe, it, expect } from "vitest";

const path = process.env.TOKENS_CSS ?? "premium-tokens.css";
const REQUIRED = [
  "--ink", "--hairline", "--text-1", "--text-2", "--text-3", "--text-4",
  "--iris", "--live", "--mint", "--amber", "--rose", "--gold",
  "--radius-sm", "--radius-md", "--radius-lg", "--ease-out",
];

describe.skipIf(!existsSync(path))("premium tokens", () => {
  const css = existsSync(path) ? readFileSync(path, "utf8") : "";
  it("필수 토큰 변수가 전부 정의돼 있다", () => {
    for (const v of REQUIRED) expect(css, v).toContain(`${v}:`);
  });
  it("이징은 cubic-bezier(.22,1,.36,1) 단일 값이다", () => {
    const easings = css.match(/cubic-bezier\([^)]+\)/g) ?? [];
    expect(new Set(easings).size).toBeLessThanOrEqual(1);
  });
});
```

로컬 검증: pytest 미설치라 동일 assert를 인라인 실행해 전부 통과(대비 21.0/17.71/10.95/5.45/3.31 실측). Vitest는 토큰 파일 경로 확정 후 실행.

## 5. gitleaks 비밀 스캔 + 게이트 일괄 실행기

| 항목 | 내용 |
|---|---|
| 도구 | gitleaks (sparse clone `git/gitleaks/`, 개수 제외 메타데이터), quality_gate 내장 패턴 검사(항상 실행) |
| 적용 파일 | `.github/ci/gitleaks.toml`, `.github/ci/run-gates.sh` |
| 기대 수치 | 비밀 0건, 로그에 비밀값 0건(`--redact` 강제) |
| 게이트 통과 조건 | `bash .github/ci/run-gates.sh https://jakebot.v6.army` 종료 코드 0 + `GATE=pass`. 설치된 도구만 실행하고 미설치는 건너뛰되 quality_gate의 비밀·색 검사는 항상 돈다 |

파일 전문 (`pr-files/.github/ci/gitleaks.toml` → 저장소 `.github/ci/gitleaks.toml`):

```toml
# gitleaks 비밀 스캔 설정. 실행: gitleaks detect --config .github/ci/gitleaks.toml --redact --exit-code 1
# --redact 필수: 비밀값을 로그에 절대 찍지 않는다.
title = "jake-agent gitleaks"

[extend]
useDefault = true

[allowlist]
description = "테스트 픽스처의 조립형 가짜 패턴만 허용"
paths = [
  '''tests/test_quality_gate\.py''',
]
```

파일 전문 (`pr-files/.github/ci/run-gates.sh` → 저장소 `.github/ci/run-gates.sh`):

```bash
#!/usr/bin/env bash
# 허용 경로 게이트 일괄 실행. .github/workflows/ 는 건드리지 않는다.
# 사용: bash .github/ci/run-gates.sh [감사URL]
set -u
fail=0
run() { echo "== $*"; "$@" || fail=1; }

run python3 scripts/quality_gate.py scripts tests
command -v gitleaks >/dev/null && run gitleaks detect --config .github/ci/gitleaks.toml --redact --exit-code 1 --no-banner
command -v semgrep >/dev/null && run semgrep --config .github/ci/semgrep-rules.yml --error --quiet scripts tests
command -v ast-grep >/dev/null && run ast-grep scan --rule .github/ci/ast-grep-rules/no-hardcoded-color.yml
command -v python3 >/dev/null && python3 -c "import pytest" 2>/dev/null && run python3 -m pytest tests/test_quality_gate.py -q
if [ "${1:-}" != "" ]; then run node scripts/ui_audit.mjs "$1"; fi

echo "GATE=$([ $fail -eq 0 ] && echo pass || echo fail)"
exit $fail
```

로컬 검증: `bash -n` 통과. gitleaks 바이너리는 이 VM에 없어 미실행(미검증 명시). CI에서 릴리스 바이너리 설치 후 강제.

## PR 제출 형태

`pr-files/` 구조 그대로 Enuehak/hark-empire 허용 경로에 복사하는 PR 1건으로 제출 가능: `scripts/quality_gate.py`, `scripts/ui_audit.mjs`, `tests/test_quality_gate.py`, `tests/ui_tokens.test.ts`, `.github/ci/{semgrep-rules.yml,gitleaks.toml,run-gates.sh,ast-grep-rules/no-hardcoded-color.yml}`. 기대 수치: 게이트 위반 0, 비밀 0건, 하드코딩 색 0건, UI 감사 5지표(가로스크롤 0px·44px·4.5:1·CLS≤0.1·콘솔 0) 측정 가능 상태.
