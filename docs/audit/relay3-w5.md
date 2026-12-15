# 릴레이 사이클3 w5 실측 (T3)

- 측정 시각: 2026-12-15 08:17 KST
- 기준 커밋: `416d998` (측정 시작 시점 HEAD, 작업 트리 변경 0건)
- 범위: `docs/audit/` 새 문서 1건만 추가 (Add-Only). 코드·기존 문서 수정 없음.

## 실측 결과

| 항목 | 명령 | 결과 |
|---|---|---|
| 전체 테스트 (e2e 제외) | `PYTHONPATH=scripts ~/workspace/tools/venv/bin/python -m pytest tests -q --ignore=tests/test_e2e.py` | 89 passed in 0.89s, 종료코드 0 |
| 정적 검사 | `ruff check --isolated --select E9,F63,F7,F82 scripts tests` (ruff 0.17.7) | All checks passed, 종료코드 0 |

## 테스트 파일별 `def test_` 개수 (grep 실측)

| 파일 | 개수 |
|---|---|
| tests/test_aggregate.py | 10 |
| tests/test_hark_tasks.py | 19 |
| tests/test_model_rate_limit.py | 25 |
| tests/test_ops.py | 17 |
| tests/test_swarm.py | 5 |
| tests/test_swarm_coverage.py | 13 |
| 합계 (e2e 제외) | 89 |

- 위 합계 89가 pytest 통과 수 89와 일치한다.
- `tests/test_e2e.py`는 `def test_` 2건이 있으나 이번 실행에서 제외했으므로
  통과·실패를 주장하지 않는다.
- `scripts/*.py`와 `tests/test_*.py` 합산 줄 수는 측정 시점 4,668줄이다.
- `docs/audit/`에는 측정 시점 `20261215-relay-followup.md` 1건,
  `govern/ops-requests/`에는 `20261215-relay.json`,
  `20261215-relay2.json` 2건이 있었다.

## 미확인

- 상위 점수·퍼센트는 재측정하지 않았으므로 이 문서에 적지 않는다.
- 이 패치의 업로드·병합·착지 여부는 이 워커가 확인하지 않았다.
  업로드 전 상태이며, 착지 완료로 읽으면 안 된다.
