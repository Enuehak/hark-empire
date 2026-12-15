# 릴레이 21:16 w5 감사 근거 (2026-12-15)

이 문서는 이 사이클에서 직접 실행해 확인한 근거만 적는다.
확인하지 않은 항목은 "미확인"으로 남기고, 해결됐다고 쓰지 않는다.
상위 %·점수는 재측정한 값이 없어 넣지 않았다.

## 실측 환경

- 작업 폴더: `~/workspace/hark-empire-relay-w5` (T3, allowed: `docs/audit/`, `govern/ops-requests/`)
- 기준 커밋(HEAD): `416d998 feat(T7): scan_summary_line 스캔 요약 줄+테스트`
- 직전 커밋: `cc6def2 fix(T5): findings severity 누락·비dict 레코드에서 집계가 죽지 않게`,
  `043abe3 feat(T1): ReminderQueue.next_due 추가+테스트`
- 작업 시작 시 `git status --short` 출력 없음 (변경 없음)

## 검증 명령과 실제 출력

```text
$ PYTHONPATH=scripts ~/workspace/tools/venv/bin/python -m pytest tests -q --ignore=tests/test_e2e.py
89 passed in 0.41s
pytest_exit=0

$ ~/workspace/tools/venv/bin/ruff check --isolated --select E9,F63,F7,F82 scripts tests
All checks passed!
ruff_exit=0
ruff 0.17.7
```

- 기존 감사 문서(`20261215-relay-followup.md`)의 마지막 실측은 84 passed였고,
  이번 실측은 89 passed다. 차이 5건은 그 사이 커밋들의 테스트 추가로 보이나,
  건별 대조는 이 사이클에서 하지 않았다 (미확인).
- `tests/test_e2e.py`는 명령에서 제외했다. e2e 통과 여부는 미확인이다.

## 테스트 파일별 `def test_` 개수 (grep 실측)

| 파일 | 개수 |
|---|---|
| tests/test_aggregate.py | 10 |
| tests/test_e2e.py | 2 (이번 실행에서 제외) |
| tests/test_hark_tasks.py | 19 |
| tests/test_model_rate_limit.py | 25 |
| tests/test_ops.py | 17 |
| tests/test_swarm.py | 5 |
| tests/test_swarm_coverage.py | 13 |

합계 91건 중 e2e 2건을 빼면 89건으로, pytest 결과 89 passed와 일치한다.

## ops-requests 등록 상태 (파일 실측)

- `govern/ops-requests/20261215-relay.json`: 액션 2건
  (`fleet_deep_check` TLS D-14 실측, `gate_report` npm audit unparsed 분리)
- `govern/ops-requests/20261215-relay2.json`: 액션 2건
  (`ui_polish` UI 모바일 겹침·접근성 실측, `stability_perf_audit` 커버리지 % 재측정)
- 합계 4건. 이 사이클에서 새로 등록하거나 닫은 액션은 없다.

## 미확인 항목

- 테스트 커버리지 %: 측정하지 않았다. 추정치를 적지 않는다.
- UI 모바일 겹침·접근성: 이 사이클에서 실측하지 않았다.
- TLS D-14 경고의 실제 출력: 이 사이클에서 실행해 확인하지 않았다.
- 업로드·PR 병합(착지) 여부: 이 작업은 업로드 금지라 확인하지 않았다.
  pending 패치를 착지 완료라고 쓰지 않는다.
- 비밀값은 이 문서에 적지 않았다.
