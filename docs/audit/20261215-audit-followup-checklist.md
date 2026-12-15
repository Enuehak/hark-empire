# 감사 감점 항목 후속 체크리스트 (2026-12-15, 중복 제거판)

기존 문서 `docs/audit/20261215-relay-followup.md`와
`govern/ops-requests/20261215-relay.json`,
`govern/ops-requests/20261215-relay2.json`(합계 action 4건)을 읽고,
같은 항목이 여러 곳에 적힌 것을 한 줄로 합친 체크리스트다.
새 감점 항목을 지어내지 않았고, 확인한 것만 적었다.

## 이 문서 작성 시점 로컬 실측 (이 복사본 기준)

- `PYTHONPATH=scripts python -m pytest tests -q --ignore=tests/test_e2e.py`
  → 89 passed.
- `ruff check --isolated --select E9,F63,F7,F82 scripts tests` → 통과(0건).
- 아래 항목의 코드가 이 복사본에 있어도, 업로드가 pending이면
  "해결"이 아니다. 착지(PR 병합) 확인 전까지 체크를 닫지 않는다.

## 중복 제거 후 항목 (6건)

### 1. repo_scan 클론 실패가 성공처럼 남는 문제

- [ ] 업로드된 수정 패치의 자동 검증 결과 확인
- [ ] PR 병합 여부 확인 후에만 상태 변경
- 근거: 기존 문서 표 1행. 로컬 `scripts/ops.py`에는 클론 실패 시
  `error`를 돌려주는 경로와 `repo_scan_failed` 판정이 있다(코드 확인).

### 2. 감사 도구 파싱 실패가 "취약점 0"으로 읽히는 문제

기존 문서에서는 pip-audit, npm audit, gitleaks가 따로 적혔으나
원인이 같아 한 항목으로 합친다.

- [ ] pip-audit: `pip_audit_unparsed` 분리 노출 착지 확인
- [ ] npm audit: `npm_audit_unparsed` 분리 노출 착지 확인
  (ops-request `gate_report` 1건으로 등록됨)
- [ ] gitleaks: 파싱 불가 시 `None`(0 아님) 반환 착지 확인
- 로컬 확인: `scripts/ops.py`에 세 분리 로직이 있고
  `tests/test_ops.py`에 경계 테스트가 있다. 착지는 미확인.

### 3. request_cost가 content=None에서 예외

- [ ] 수정 패치 검증·PR 병합 확인
- 근거: 기존 문서 표 3행. 이 문서에서는 재현을 다시 하지 않았으므로
  현재 상태는 "수정 제출 (pending)" 그대로 둔다.

### 4. 테스트 커버리지 부족

- [ ] 대표 모듈(swarm·agent_aggregate·model_rate_limit·ops)
  커버리지 % 재측정 (ops-request `stability_perf_audit` 1건)
- [ ] 재측정한 수치만 기록하고, 추정 %는 적지 않기
- 로컬 확인: pytest 89 passed(기존 문서 마지막 기록 84 passed).
  커버리지 % 자체는 아직 미측정이다.

### 5. TLS 만료 D-14 경고

- [ ] 실제 대상에 대해 경고 출력 실측
  (ops-request `fleet_deep_check` 1건)
- 로컬 확인: `scripts/ops.py`에 `tls_status`/`tls_line`이 있고
  D-14 경계 테스트가 있다. 실서버 출력은 미확인이라 닫지 않는다.

### 6. UI 모바일 겹침·접근성

- [ ] 뷰포트 360·768·1440에서 겹침과 44px 미만 터치타깃 실측
  (ops-request `ui_polish` 1건)
- [ ] 실측 전에는 해결로 표시하지 않기
- 상태: 미확인(기존 문서와 동일, 이번에도 실측 안 함).

## 닫는 순서 제안

1. pending 패치들의 자동 검증·PR 병합 확인 (항목 1·2·3 공통 선행 조건)
2. 커버리지 % 재측정 (항목 4) — 수치 없이 점수를 말하지 않기 위함
3. TLS 실측 (항목 5), UI 실측 (항목 6) — 실측 결과가 있어야 닫을 수 있음

## 원칙 (기존 문서에서 유지)

- pending 업로드는 착지 완료가 아니다.
- 상위 %·점수는 재측정한 값만 적는다. 이 문서에는 점수를 넣지 않았다.
- 비밀값은 적지 않는다. 이름만 언급한다.
