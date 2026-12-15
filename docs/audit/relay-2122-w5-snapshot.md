# 릴레이 21:22 w5 감사 스냅샷 (T3)

이 문서는 로컬 복사본에서 직접 확인한 근거만 적는다.
확인하지 않은 항목은 "미확인"으로 남기고, 해결됐다고 쓰지 않는다.

## 기준점

- 로컬 HEAD: `416d998 feat(T7): scan_summary_line 스캔 요약 줄+테스트`
- 직전 커밋 7개: `cc6def2`(T5), `043abe3`(T1), `6d686bc`(T6),
  `6ac08ce`(T8), `42b9978`(T5), `bcad464`(T2), `45da9e5`(T1)
- `scripts/*.py` 15개, `tests/*.py` 8개 (conftest·test_e2e 포함)

## 검증 실측 (이 스냅샷 작성 시점)

- `PYTHONPATH=scripts python -m pytest tests -q --ignore=tests/test_e2e.py`
  → 89 passed
- `ruff check --isolated --select E9,F63,F7,F82 scripts tests`
  → All checks passed

## 감사 후속 문서·요청 현황

- `docs/audit/20261215-relay-followup.md` 존재. 감사 감점 항목별
  근거·상태·남은 조치를 표로 정리하고 있으며, 전 항목이
  "수정 제출 (pending)" 또는 "미확인" 상태다.
- `govern/ops-requests/20261215-relay.json`: 액션 2건
  (`fleet_deep_check` TLS D-14 실측, `gate_report` npm audit unparsed 분리)
- `govern/ops-requests/20261215-relay2.json`: 액션 2건
  (`ui_polish` 모바일 겹침·접근성 실측,
  `stability_perf_audit` 커버리지 % 재측정)
- 위 4건이 실제로 처리됐는지는 이 복사본에서 미확인이다.

## 원칙

- 업로드 pending 패치는 착지 완료가 아니다. PR 병합 확인 전까지
  어떤 항목도 "해결"로 바꾸지 않는다.
- 상위 %·점수는 재측정한 값만 적는다. 이 문서에는 재측정하지 않은
  점수를 넣지 않았다.
- 비밀값은 이 문서에 적지 않는다.
