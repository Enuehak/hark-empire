# 사이클4 w5 T3 pending 착지 점검 (2026-12-15)

이 문서는 로컬 복사본에서 직접 실측한 값만 적는다.
업로드·PR 병합은 이 워커가 하지 않으므로, 착지 완료로 쓰지 않는다.
상위 %·점수는 재측정하지 않았으므로 넣지 않는다.

## 실측 (이 워커, 작성 시점)

| 항목 | 실측값 | 재현 명령 |
|---|---|---|
| HEAD | `416d998 feat(T7): scan_summary_line 스캔 요약 줄+테스트` | `git log --oneline -1` |
| pytest | 89 passed in 0.34s | `PYTHONPATH=scripts ~/workspace/tools/venv/bin/python -m pytest tests -q --ignore=tests/test_e2e.py` |
| ruff | All checks passed (E9,F63,F7,F82) | `ruff check --isolated --select E9,F63,F7,F82 scripts tests` |
| 기존 감사 문서 | `docs/audit/` 1개 (`20261215-relay-followup.md`) | `ls docs/audit/` |
| ops-request | `govern/ops-requests/` 2개 (`20261215-relay.json`, `20261215-relay2.json`) | `ls govern/ops-requests/` |

## pending 판정 규칙

- 로컬 커밋, 패치 파일, 체크포인트 언급, 저장소 착지는 서로 다른 상태다.
- 패치가 업로드 pending이면 상태는 "제출 대기/pending"으로만 적는다.
- 착지 완료는 업로드 검증 또는 PR 병합을 직접 확인한 뒤에만 적는다.
- 실패한 검증은 숨기지 않고 실패 수치 그대로 기록한다.

## 착지 전 점검 순서

1. 패치에 비밀값이 없는지 확인한다 (이름만 언급, 값 금지).
2. 패치가 allowed_paths(`docs/audit/`, `govern/ops-requests/`) 밖 파일을 건드리지 않는지 확인한다.
3. 위 pytest·ruff 명령을 착지 대상 브랜치에서 다시 실행해 수치를 새로 적는다.
4. 업로드 id와 검증 결과를 받은 뒤에만 이 문서의 상태를 갱신한다.

## 미검증

- 업로드 여부, PR 병합 여부: 이 워커 범위 밖이라 미검증이다.
- 상위 점수·진행률: 재측정하지 않아 미기재다.
