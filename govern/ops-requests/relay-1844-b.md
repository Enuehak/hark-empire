# Relay 1844 B — T3 운영 요청 메모

- 사이클: 6 / 워커: w6 / 태스크: T3
- 허용 경로: `docs/audit/`, `govern/ops-requests/`
- 방식: Add-Only 최소 패치, 기존 파일 수정 없음
- 비밀값·유료·파괴 작업: 없음
- 검증: `PYTHONPATH=scripts pytest tests -q --ignore=tests/test_e2e.py`, ruff E9,F63,F7,F82
- 제출: format-patch 파일로만 전달, 직접 업로드 없음 (총괄 검증 후 업로드)
- 착지 상태: pending — 패치 제출 전에는 완료로 표기하지 않음
