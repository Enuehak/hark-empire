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
