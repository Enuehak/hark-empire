# 릴레이 21:13 w5 감사 스냅샷 (2026-12-15)

이 문서는 기존 근거만으로 쓴다. 새 실측을 주장하지 않으며,
근거 파일에 없는 항목은 해결로 표시하지 않는다.

## 근거 파일

- `docs/audit/20261215-relay-followup.md` — 감사 후속 정리 본문.
- `govern/ops-requests/20261215-relay.json` — 남은 조치 2건
  (TLS D-14 실측, npm audit unparsed 분리).
- `govern/ops-requests/20261215-relay2.json` — 남은 조치 2건
  (UI 모바일 겹침·접근성 실측, 커버리지 % 재측정).

## 기존 문서가 말하는 상태

| 항목 | 기존 문서의 상태 표기 |
|---|---|
| repo_scan 클론 실패 종료코드 | 수정 제출 (pending) |
| pip-audit 파싱 실패 은폐 | 수정 제출 (pending), `pip_audit_unparsed` 분리 |
| request_cost content=None 예외 | 수정 제출 (pending) |
| 테스트 커버리지 부족 | 보강 제출 (pending) |
| TLS 만료 D-14 경고 | 본문 표에서는 미확인, 추가 실측 2에서 판정 코드 투입·pending |
| UI 모바일 겹침·접근성 | 미확인 |

## 로컬 실측 수치 (기존 문서 + 이번 사이클 재실행)

- 기존 문서: 기준선 23 passed → 60 → 74 → 84 passed,
  ruff(E9,F63,F7,F82) 0건 유지로 기록됨.
- 이번 사이클 재실행: `pytest tests -q --ignore=tests/test_e2e.py`
  89 passed, `ruff check --isolated --select E9,F63,F7,F82 scripts tests`
  All checks passed.
- 커버리지 %는 기존 문서 기준 미측정이다. 이 문서에도 추정 %를 넣지 않는다.

## 원칙 재확인

- `pending` 업로드는 착지 완료가 아니다. PR 병합 확인 전까지
  어떤 항목도 "해결"로 바꾸지 않는다.
- 상위 %·점수는 재측정한 값만 적는다.
- 비밀값은 적지 않는다. 이름만 언급한다.
