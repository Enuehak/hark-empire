# 릴레이 1838-A 실측 메모 (T3, 워커 w5)

- 일시: 2026-12-15 18:37 KST (사이클3)
- 기준 커밋: `416d998` (feat(T7): scan_summary_line 스캔 요약 줄+테스트)
- 작업 위치: `~/workspace/hark-empire-relay-w5-1838` (원본 복제본, 원본 무수정)
- 허용 경로: `docs/audit/`, `govern/ops-requests/` — 이 파일은 후자에 Add-Only로 추가

## 실측 수치

| 항목 | 값 |
|---|---|
| pytest (e2e 제외) | 89 passed, 0 failed, 0.40s |
| ruff `--isolated --select E9,F63,F7,F82` (scripts+tests) | All checks passed |
| scripts+tests 파이썬 파일 | 26개 |
| tests 파일 | 8개 |
| `def test_` 정의 수 | 91개 (파라미터화 포함 시 실행 89건) |
| scripts+tests 총 라인 | 4,689줄 |

## 메모

- 기준선에서 테스트·린트 모두 통과 상태임을 확인했다. 이 메모는 코드 변경 없이
  실측 기록만 남기는 Add-Only 패치다.
- 상위 % (top-%)는 이번 사이클에서 재측정하지 않았으므로 기록하지 않는다.
- 업로드는 총괄이 맡는다. 이 워커는 패치 파일 제출까지만 한다.
