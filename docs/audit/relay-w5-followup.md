# 감사 후속 정리 — 릴레이 워커 w5 (T3, 2026-12-15)

## 출처·범위

- 지시된 원본 `docs/audit/20261213-1115.md`는 이 작업 복사본에 **없다**
  (2026-12-15 w5 폴더 실측: `docs/audit/`에는 `20261215-relay-followup.md` 1건만 존재).
- 따라서 이 문서는 기존 `docs/audit/20261215-relay-followup.md`(이종 AI 감사
  55/100 감점 항목 정리)를 근거로, 각 항목을 이 복사본 코드·테스트로
  다시 재현·확인한 결과만 적는다. 확인 못 한 항목은 "미확인"으로 남긴다.
- 점수·상위 %는 재측정하지 않았으므로 이 문서에 넣지 않는다.
- 비밀값은 적지 않는다. 이름만 언급한다.

## 항목별 근거·재현·해결 여부 (이 복사본 실측)

| 항목 | 근거·재현 (파일:위치) | 상태 |
|---|---|---|
| repo_scan 클론 실패가 종료코드 0으로 남음 | `scripts/ops.py:40` 클론 실패 시 `error` 반환, `scripts/ops.py:68` `repo_scan_failed()`가 이를 실패로 판정, `scripts/ops.py:207` main 종료 판정에 포함. `tests/test_ops.py:24` 클론 실패 케이스 고정 | 로컬 코드·테스트 존재. 업로드/PR 착지 미확인 → 해결로 표시 안 함 |
| pip-audit 파싱 실패가 취약점 0으로 읽힘 | `scripts/ops.py:82` `pip_audit_summary()`가 `(vulns, unparsed)` 분리 반환, `scripts/ops.py:54` `pip_audit_unparsed` 노출. `tests/test_ops.py` unparsed 케이스(`["garbage","",None] == (0,3)`) | 로컬 코드·테스트 존재. 착지 미확인 |
| npm audit 파싱 실패 은폐 가능 | `scripts/ops.py:99` `npm_audit_summary()`, `scripts/ops.py:61` `npm_audit_unparsed` 노출, `scripts/ops.py:192` 요약 줄 표기. `tests/test_ops.py` unparsed 집계 케이스 | 로컬 코드·테스트 존재. 착지 미확인 |
| gitleaks 파싱 실패가 0으로 읽힘 | `scripts/ops.py:149` `gitleaks_findings_count()` 파싱 불가 시 `None`(0 아님) 반환 | 로컬 코드 존재. 착지 미확인 |
| request_cost가 content=None에서 예외 | `scripts/model_rate_limit.py:43` `request_cost()`가 None/비문자열 content를 0바이트로 처리, 예외 없음 | 로컬 코드 존재. 착지 미확인 |
| TLS 만료 D-14 경고 없음 | `scripts/ops.py:117` `tls_status()`(14일 이내 `warn`, 만료 `expired`, 비정상 입력 `unknown`), `scripts/ops.py:135` `tls_line()`, `scripts/ops.py:30,204` 리포트 연결. `tests/test_ops.py:79-100` 경계(D-14/D-15/만료/NaN) 고정 | 로컬 코드·테스트 존재. 실서버 만료일 실측은 안 함. 착지 미확인 |
| 테스트 커버리지 부족 | 아래 실측 수치 참조. 커버리지 % 자체는 미측정 | 보강 진행 중. % 재측정 요청은 `govern/ops-requests/20261215-relay2.json`에 등록됨 |
| UI 모바일 겹침·접근성 | 이 사이클에서 실측 안 함 | 미확인. 요청은 `govern/ops-requests/20261215-relay2.json`에 등록됨 |

## 이번 실측 수치 (2026-12-15, w5 복사본)

- `PYTHONPATH=scripts ~/workspace/tools/venv/bin/python -m pytest tests -q --ignore=tests/test_e2e.py -k audit`
  → **4 passed, 85 deselected**
- 같은 명령 전체 → **89 passed** (기존 문서 기록 기준선 23 → 84 → 이번 89)
- `ruff check --isolated --select E9,F63,F7,F82 scripts tests` → **All checks passed (0건)**

## 남은 조치

- 위 코드 항목 전부 업로드 pending 여부·PR 병합을 이 워커가 확인하지 못했다.
  병합 확인 전까지 어떤 항목도 "해결"로 바꾸지 않는다.
- 미확인 2건(UI 모바일 실측, 커버리지 % 재측정)은
  `govern/ops-requests/20261215-relay.json`, `20261215-relay2.json`에
  이미 등록돼 있어 중복 등록하지 않는다.
- 원본 감사 문서 `docs/audit/20261213-1115.md`가 상위 브랜치에 있는지
  확인이 필요하다. 없으면 이 문서와 `20261215-relay-followup.md`가
  감점 항목의 유일한 기록이다.
