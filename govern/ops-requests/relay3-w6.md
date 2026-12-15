# ops-request (relay 사이클3 w6, T3)

## 조치 1건: pending 패치 착지 확인 게이트

- kind: `gate_report`
- severity: `warn`
- 배경: `docs/audit/20261215-relay-followup.md`의 수정·보강 항목은 전부
  업로드 pending 상태로 기록돼 있다. pending은 착지 완료가 아니며,
  PR 병합·자동 검증 통과를 확인하기 전에는 어떤 항목도 "해결"로
  바꾸면 안 된다.
- 요청: pending 패치 목록을 업로드 id 기준으로 대조해, 각 패치의
  상태를 `pending` / `검증 통과` / `병합됨` / `실패` 중 하나로
  실측 기록하세요. 확인 수단(검증 응답·PR 번호·병합 커밋 해시)을
  함께 남기고, 확인 못 한 패치는 `pending`으로 유지하세요.
- 완료 기준: 패치별 상태와 근거가 한 표로 남고, 근거 없는
  "해결" 표기가 0건일 것.
- 금지: 비밀값 기록, 추정 %·점수 기재, allowed_paths 밖 수정.
