# 정적 감사 실측 (2026-12-15 릴레이 사이클5, T3)

로컬 복사본에서 직접 실행·검색한 수치만 적는다. 추정 %·점수는 넣지 않는다.
이 문서는 감사 기록이며, 코드 수정이나 착지 완료를 뜻하지 않는다.

## 실측 명령과 결과

| 검사 | 명령 | 결과 |
|---|---|---|
| 테스트 | `PYTHONPATH=scripts ~/workspace/tools/venv/bin/python -m pytest tests -q --ignore=tests/test_e2e.py` | 89 passed in 0.32s, 종료코드 0 |
| 린트 | `~/workspace/tools/venv/bin/ruff check --isolated --select E9,F63,F7,F82 scripts tests` | All checks passed, 종료코드 0 |
| 규모 | `wc -l scripts/*.py` / `wc -l tests/test_*.py` | scripts 15개 파일 3,841줄, 테스트 7개 파일 827줄 |

## 검색 실측 (scripts/, tests/)

| 패턴 | 건수 | 비고 |
|---|---|---|
| bare `except:` | 0 | `scripts/*.py`, `scripts/hark_tasks/*.py` 기준 |
| `except Exception` | 65 | 대부분 `# noqa: BLE001` 주석 동반. 실패를 조용히 삼키는지는 건별 확인 필요 (미확인) |
| `TODO` / `FIXME` | 0 | `scripts/*.py`, `tests/*.py` 기준 |
| `shell=True` | 4 | `scripts/ops.py` 1건, `scripts/ui.py` 3건. `ui.py`는 f-string으로 명령을 조립함 |
| `innerHTML` | 0 | `scripts/` 기준 |

## 판단과 남은 조치

- `shell=True` 4건은 입력이 외부에서 올 경우 명령 주입 위험이 있다.
  특히 `scripts/ui.py`의 f-string 조립 3건은 인자 배열 방식 전환을 검토할 것.
  이 사이클에서는 코드를 고치지 않았으므로 상태는 "미수정"이다.
  (ops-request 종류 제안: stability_perf_audit 또는 gate_report)
- `except Exception` 65건은 건수가 많아, 실패가 집계에서 0으로 읽히는
  경로가 있는지 표본 확인이 필요하다. 전수 확인은 하지 않았다 (미확인).
- 테스트 89 passed는 로컬 복사본 기준이다. 업로드·PR 병합 확인 전까지
  착지 완료라고 쓰지 않는다.

## 원칙

- 비밀값은 이 문서에 적지 않는다. 이름만 언급한다.
- 재측정하지 않은 상위 %·점수는 적지 않는다.
- 확인하지 못한 항목은 "미확인"으로 남긴다.
