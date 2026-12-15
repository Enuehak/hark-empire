# 감사 재현·검증 체크리스트 (relay 21:03 w5, T3)

근거 문서: `docs/audit/20261215-relay-followup.md` (이 폴더의 기존 감사 문서 1건).
관련 등록: `govern/ops-requests/20261215-relay.json`, `govern/ops-requests/20261215-relay2.json`
(각 2건, 합계 4건). 이 체크리스트는 그 문서·코드·테스트에서 확인한 것만 적는다.
확인 못 한 항목은 "미확인"으로 남기고, 해결됐다고 쓰지 않는다.
`pending` 업로드는 착지 완료가 아니다. PR 병합 확인 전에는 어떤 항목도 "해결"로 바꾸지 않는다.

## 공통 검증 명령 (매 사이클)

- [ ] `PYTHONPATH=scripts ~/workspace/tools/venv/bin/python -m pytest tests -q --ignore=tests/test_e2e.py`
  - 2026-12-15 이 워커 실측: `89 passed`. 근거 문서의 마지막 기록은 84 passed(기준선 23)이며,
    숫자가 다르면 이 실측값을 새 기준으로 적고 차이 원인을 커밋 로그에서 확인한다.
  - 실패가 1건이라도 있으면 해당 항목을 "수정 제출"로 올리지 않고 checkpoint에 failed로 보고한다.
- [ ] `ruff check --isolated --select E9,F63,F7,F82 scripts tests`
  - 기대: `All checks passed!` (2026-12-15 이 워커 실측 동일).
- [ ] 비밀값이 패치·문서에 없는지 확인한다. 이름만 언급하고 값은 적지 않는다.
- [ ] 패치가 allowed_paths(`docs/audit/`, `govern/ops-requests/`) 밖 파일을 건드리지 않았는지
  `git diff --stat`으로 확인한다.

## 항목별 재현·검증

### 1. repo_scan 클론 실패가 종료코드 0으로 남음 (근거 문서: 수정 제출 pending)

- 코드 확인: `scripts/ops.py`의 `repo_scan_failed(result)`와, main의
  `bad = any((isinstance(x, dict) and x.get("up") == 0) or repo_scan_failed(x) for x in data)`.
- 테스트 확인: `tests/test_ops.py`
  - `repo_scan_failed({"target": "https://github.com/a/b", "error": "clone failed"}) is True`
  - 성공 스캔(`gitleaks_findings`/`gitleaks_rc` 존재)은 `False`,
    `{"target": "self"}`·`None`·`"x"`는 `True`,
    URL uptime 결과(`up`/`n`)는 repo_scan 실패로 세지 않음(`False`).
- [ ] 위 케이스가 pytest에서 통과하는지 확인한다.
- [ ] `scan_summary_line({"error": "clone failed"})`에 `FAILED`가 들어가는지 확인한다
  (`tests/test_ops.py::test_scan_summary_line`, `None` 입력은 `- scan: unknown`).

### 2. pip-audit / npm audit 파싱 실패가 취약점 0으로 읽힘 (근거 문서: 수정 제출 pending)

- 코드 확인: `scripts/ops.py`에서 `pip_audit_summary(outputs)`가
  `pip_audit_vulns`와 `pip_audit_unparsed`를 분리해 돌려주고,
  `npm_audit_summary(outputs)`가 `npm_audit`와 `npm_audit_unparsed`를 분리해 돌려준다.
- 테스트 확인: `tests/test_ops.py::test_npm_audit_summary_sums_and_counts_unparsed`
  (정상 출력 2건 + `"broken"` + `None` 입력, 빈 입력은 `({}, 0)`).
- [ ] 깨진 출력이 취약점 0으로 합쳐지지 않고 unparsed 카운트로 따로 보이는지 확인한다.
- [ ] `scan_summary_line` 출력에 `pip-audit <수> (unparsed <수>)`와
  `npm-audit <수> (unparsed <수>)` 형식이 유지되는지 확인한다.

### 3. request_cost가 content=None에서 예외 (근거 문서: 수정 제출 pending)

- 코드 확인: `scripts/model_rate_limit.py::request_cost(messages)`,
  호출처는 `scripts/models.py`.
- 테스트 확인: `tests/test_model_rate_limit.py::test_request_cost_tolerates_bad_content`
  (`content=None` 등 나쁜 입력이 빈 content 기준값과 같고,
  `request_cost([]) == request_cost(None)`이며,
  `[{"content": "ab"}, {"content": None}]`는 기준값 + 16 + 2).
- [ ] 위 케이스와 UTF-8 경계(`test_request_cost_emoji_utf8`: 이모지 1자 - `a` 1자 = 3)가
  통과하는지 확인한다.

### 4. 테스트 커버리지 부족 — swarm·aggregate (근거 문서: 보강 제출 pending)

- 근거 문서 기록: 기준선 23 passed → 54 → 60 → 74 → 84 passed로 단계 보강.
  이 워커 실측은 89 passed(위 공통 명령). 커버리지 % 자체는 근거 문서 기준 미측정이다.
- 관련 테스트 파일: `tests/test_swarm.py`, `tests/test_swarm_coverage.py`,
  `tests/test_aggregate.py`, `tests/test_ops.py`, `tests/test_model_rate_limit.py`,
  `tests/test_hark_tasks.py` (`tests/test_e2e.py`는 공통 명령에서 제외).
- [ ] `failure_causes`(timeout/network/selector/other) 집계가 성공 샤드를 세지 않는지
  `tests/test_swarm_coverage.py::test_build_ops_failure_causes_counts_only_failed`로 확인한다.
- [ ] 커버리지 %를 적을 때는 재측정한 값만 적는다. 추정 % 금지
  (ops-request `stability_perf_audit`: swarm·agent_aggregate·model_rate_limit·ops 재측정).

### 5. TLS 만료 D-14 경고 (근거 문서: 미확인 → 추가 실측 2에서 로컬 코드 반영, pending)

- 코드 확인: `scripts/ops.py::tls_status(days_left)`, `tls_line(result)`,
  스캔 결과의 `tls_expires`/`tls_days_left`/`tls_status` 필드.
- 테스트 확인: `tests/test_ops.py`
  - `tls_status(-1) == "expired"`, `tls_status(0) == "warn"`, `tls_status(14) == "warn"`,
    `tls_status(15) == "ok"`, `tls_status(90) == "ok"`.
  - 나쁜 입력은 `"unknown"`이며 절대 `"ok"`가 되지 않는다(`test_tls_status_unknown_never_ok`).
  - `tls_line`: 만료 시 `EXPIRED`, D-14에 `WARNING`, 30일은 `- TLS: 30 days left`,
    빈 dict·NaN은 `unknown`.
- [ ] 경계값 -1/0/14/15가 위 기대값과 일치하는지 확인한다.
- [ ] 실제 대상 도메인으로 실측했는지는 별도 확인한다. 로컬 단위 테스트 통과만으로
  "실측 완료"라고 쓰지 않는다 (ops-request `fleet_deep_check`).

### 6. UI 모바일 겹침·접근성 (근거 문서: 미확인)

- 이 체크리스트 작성 시점에도 실측하지 않았다. 상태는 "미확인"으로 유지한다.
- ops-request `ui_polish` 기준: 뷰포트 3종(360·768·1440)에서 겹침과
  44px 미만 터치타깃을 실측해 위반 목록을 남긴다.
- [ ] 실측 전에는 해결·통과로 표시하지 않는다.

## ops-request 대조

- [ ] `govern/ops-requests/20261215-relay.json`: `fleet_deep_check`(TLS D-14 실측),
  `gate_report`(npm audit unparsed 분리) 2건이 위 5·2번 항목과 대응하는지 확인한다.
- [ ] `govern/ops-requests/20261215-relay2.json`: `ui_polish`(모바일 겹침·접근성),
  `stability_perf_audit`(커버리지 % 재측정) 2건이 위 6·4번 항목과 대응하는지 확인한다.
- [ ] 새 남은 조치가 생기면 기존 파일을 덮지 말고 새 ops-request 파일로 등록한다.

## 보고 원칙

- 상위 %·점수는 재측정한 값만 적는다. 재측정 못 하면 audit에 넣지 않는다.
- pytest 수치·ruff 결과는 실행한 명령의 실제 출력으로만 보고한다.
- 업로드 id가 있어도 pending이면 착지 완료라고 말하지 않는다.
