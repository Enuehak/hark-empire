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
