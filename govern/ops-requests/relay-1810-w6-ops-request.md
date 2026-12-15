# 운영 요청 메모 (relay-1810 w6, 사이클3 T3)

- 날짜: 2026-12-15
- 기준: main `e0b7050` (`e0b7050cf63914a882fbc95663aab2f797689756`), 브랜치 `relay-1810-w6`
- 요청: 저장소에 추적 중인 `.orig` 백업 파일의 유지 여부를 소유자가 결정해 주세요.
- 실측 근거 (2026-12-15, `git ls-files | grep -E '\.(orig|rej|bak)$'`):
  - `scripts/agent_aggregate.py.orig` — 32,988 bytes
  - `scripts/agent_ui.py.orig` — 21,551 bytes
  - `scripts/shot.py.orig` — 975 bytes
  - `scripts/swarm.py.orig` — 69,028 bytes
  - `tests/test_model_rate_limit.py.orig` — 8,432 bytes
  - 합계 5개, 132,974 bytes. 이전 메모(`relay-1757-w6-ops-request.md`, main `6fdcbb1`) 시점 3개에서 2개(`scripts/agent_ui.py.orig`, `scripts/shot.py.orig`)가 늘었습니다.
  - 같은 기준 추적 파일 총 98개(`git ls-files | wc -l`), 테스트 파일 38개, `scripts/*.py` 16개.
- 제안: 필요 없으면 별도 PR로 제거하고, 필요하면 보관 이유를 문서에 남겨 주세요. Add-Only 규칙상 이 패치에서는 삭제하지 않았습니다.
