# 릴레이 1840 실측 메모 (T3, w6, 사이클4)

2026-12-15 18:40 KST 사이클에서 로컬 복사본으로 직접 측정한 값만 적는다.
추정·재측정 안 한 상위 %·점수는 넣지 않는다. 비밀값은 적지 않는다.

## 기준점

- 기준 커밋: `416d998 feat(T7): scan_summary_line 스캔 요약 줄+테스트`
- 작업 폴더: `~/workspace/hark-empire-relay-w6-1840` (원본 클론, Add-Only)
- 허용 경로: `docs/audit/`, `govern/ops-requests/` — 이 파일 1개만 추가

## 실측 수치

| 항목 | 명령 | 결과 |
|---|---|---|
| 테스트 | `PYTHONPATH=scripts python -m pytest tests -q --ignore=tests/test_e2e.py` | 89 passed in 1.82s |
| 정적 검사 | `ruff check --isolated --select E9,F63,F7,F82 scripts tests` | All checks passed (0건) |
| 코드 규모 | `wc -l scripts/*.py tests/*.py` | 합계 4,689줄 |
| 스크립트 모듈 | `ls scripts/` | agent_aggregate, agent_audit, agent_code, agent_probe, agent_ui, common, hark_tasks, model_rate_limit, models, ops, plan, qa_report, research, shot, swarm, ui |
| 테스트 파일 | `ls tests/` | conftest, test_aggregate, test_e2e(제외), test_hark_tasks, test_model_rate_limit, test_ops, test_swarm, test_swarm_coverage |
| 기존 ops-request | `ls govern/ops-requests/` | 20261215-relay.json, 20261215-relay2.json (2건) |

## 상태 판단

- 로컬 기준선은 89 passed로, `docs/audit/20261215-relay-followup.md`의
  마지막 기록(84 passed)보다 5건 늘었다. 증가분은 이 사이클 이전
  커밋들(T1/T5/T7 등)에서 들어온 것으로, 이 메모는 측정만 한다.
- ruff 선택 규칙(E9,F63,F7,F82) 위반 0건 유지.
- 커버리지 %는 이번에도 재측정하지 않았다. 추정치를 적지 않는다.
  기존 ops-request(`20261215-relay2.json`)의 재측정 요청이 그대로 유효하다.
- UI 모바일 겹침·접근성도 이번 사이클에서 실측하지 않았다(미확인 유지).

## 남은 조치 (ops-request 후보, 신규 등록 아님)

1. 커버리지 % 재측정 — 대표 모듈(swarm·agent_aggregate·model_rate_limit·ops).
2. UI 뷰포트 3종(360·768·1440) 겹침·44px 미만 터치타깃 실측.
3. 업로드된 패치들의 PR 병합 여부 확인 — pending은 착지 완료가 아니다.

## 원칙

- 이 메모는 측정 기록일 뿐, 어떤 항목도 "해결"로 바꾸지 않는다.
- 패치는 총괄이 검증 후 업로드한다. 이 워커는 업로드하지 않는다.
