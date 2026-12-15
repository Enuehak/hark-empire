# 감사 후속 정리 (2026-12-15 릴레이 사이클 실측)

이종 AI 감사(55/100) 감점 항목을 로컬에서 재현·확인한 결과만 적는다.
확인 못 한 항목은 "미확인"으로 남기고, 해결됐다고 쓰지 않는다.

| 항목 | 근거·재현 | 상태 | 남은 조치 (ops-request 종류) |
|---|---|---|---|
| repo_scan 클론 실패가 종료코드 0으로 남음 | `repo_scan`이 `{"error": "clone failed"}`를 돌려줘도 main의 `up == 0` 검사에 안 걸림 | 수정 제출 (pending) | gate_report — 업로드 검증·PR 확인 |
| pip-audit 파싱 실패가 취약점 0으로 읽힘 | 출력이 깨지면 `except: pass`로 조용히 0 집계 | 수정 제출 (pending): `pip_audit_unparsed` 분리 노출 | gate_report — npm audit도 같은 분리 필요 |
| request_cost가 content=None에서 예외 | `m["content"].encode`에서 AttributeError | 수정 제출 (pending) | gate_report — 검증 결과 확인 |
| 테스트 커버리지 부족 (swarm·aggregate) | 기준선 23 passed | 보강 제출 (pending): 54 passed까지 로컬 실측 | stability_perf_audit — 커버리지 % 재측정 |
| TLS 만료 D-14 경고 | 로컬 코드에 경고 출력 없음 | 미확인 (상위 브랜치 작업 존재 여부 미검증) | fleet_deep_check |
| UI 모바일 겹침·접근성 | 이 사이클에서 실측 안 함 | 미확인 | ui_polish |

## 원칙

- `pending` 업로드는 착지 완료가 아니다. 자동 검증·PR 병합 확인 후에만 해결로 바꾼다.
- 상위 %·점수는 재측정한 값만 적는다. 이 문서에는 재측정 안 한 점수를 넣지 않았다.
- 비밀값은 이 문서에 적지 않는다. 이름만 언급한다.
