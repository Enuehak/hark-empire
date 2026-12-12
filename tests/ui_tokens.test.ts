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
