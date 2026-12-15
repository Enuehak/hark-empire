# 감사·ops-request 색인 (relay-2110-w5)

이 문서는 기존 파일 두 종류만 근거로 정리한다. 새 실측·새 점수는 넣지 않는다.

- 근거 1: `docs/audit/20261215-relay-followup.md`
- 근거 2: `govern/ops-requests/20261215-relay.json`
- 근거 3: `govern/ops-requests/20261215-relay2.json`

## 감사 후속 문서가 기록한 항목

`20261215-relay-followup.md`의 표에는 6개 항목이 있다.

| 항목 | 문서에 적힌 상태 |
|---|---|
| repo_scan 클론 실패가 종료코드 0으로 남음 | 수정 제출 (pending) |
| pip-audit 파싱 실패가 취약점 0으로 읽힘 | 수정 제출 (pending) |
| request_cost가 content=None에서 예외 | 수정 제출 (pending) |
| 테스트 커버리지 부족 (swarm·aggregate) | 보강 제출 (pending) |
| TLS 만료 D-14 경고 | 미확인 |
| UI 모바일 겹침·접근성 | 미확인 |

문서가 밝힌 원칙: `pending` 업로드는 착지 완료가 아니며, 자동 검증·PR 병합
확인 후에만 해결로 바꾼다. 상위 %·점수는 재측정한 값만 적는다.

같은 문서의 추가 실측 기록은 로컬 pytest가 기준선 23 passed에서
60, 74, 84 passed로 늘었다고 적고, ruff(E9,F63,F7,F82) 0건을 유지한다고
적는다. 이 수치는 그 문서의 기록이며, 이 색인에서 다시 측정한 값이 아니다.

## ops-request 등록 현황

두 JSON 파일에 각각 action 2건씩, 합계 4건이 등록돼 있다.
두 파일 모두 `version: 1`, `source: relay-audit-followup`,
`generated: 2026-12-15`로 적혀 있다.

| 파일 | kind | title | severity |
|---|---|---|---|
| `20261215-relay.json` | fleet_deep_check | [감사] TLS 만료 D-14 경고 실측 확인 | warn |
| `20261215-relay.json` | gate_report | [감사] npm audit unparsed 분리 | warn |
| `20261215-relay2.json` | ui_polish | [감사] UI 모바일 겹침·접근성 실측 | warn |
| `20261215-relay2.json` | stability_perf_audit | [감사] 테스트 커버리지 % 재측정 | warn |

## 기록 사이 어긋남 (그대로 남김)

- `20261215-relay2.json`의 커버리지 항목 detail은 "로컬 76 passed까지 실측"이라고
  적지만, 감사 후속 문서의 마지막 추가 실측은 84 passed라고 적는다.
  어느 쪽이 최신인지는 이 파일들만으로 확정하지 않는다.
- 감사 후속 문서의 추가 실측 2는 TLS D-14 판정과 npm audit unparsed 분리가
  로컬 코드에 들어갔다고 적지만, ops-request 두 건은 여전히 등록 상태로
  남아 있다. 등록 파일이 남아 있다는 사실만으로 미해결이라고 단정하지 않는다.

## 남은 확인

- 위 4건의 ops-request가 처리·종료됐는지는 기존 파일에 기록이 없다. 미확인.
- pending 패치의 PR 병합 여부는 기존 파일에 기록이 없다. 미확인.
