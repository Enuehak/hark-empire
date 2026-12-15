# 운영 요청 메모 (relay-1814 w6, 사이클4 T3)

- 날짜: 2026-12-15
- 작업 브랜치: `relay-1814-w6`, 기준 커밋 `94e969d` (Merge pull request #122)
- 실측: `PYTHONPATH=scripts ~/workspace/tools/venv/bin/python -m pytest tests -q --ignore=tests/test_e2e.py` 결과 `795 passed, 19 subtests passed in 6.75s` — 기준선 795와 일치, 실패 0.
- 실측: `tests/*.py` 41개, `scripts/*.py` 16개 (2026-12-15 작업 폴더 기준).
- 요청: 기준선 pytest 수치(795)를 릴레이 상태 표기에 고정해, 사이클마다 재측정 없이 재사용되는 상위 %·수치가 생기지 않게 해 주세요. 수치는 매 사이클 실제 실행 결과로만 갱신하는 것을 제안합니다.
- 근거: 이번 사이클 실측이 기준선과 정확히 일치함을 확인했으므로, 이후 사이클에서 수치가 달라지면 그 차이는 해당 사이클 패치에서 비롯된 것으로 바로 판정할 수 있습니다.
