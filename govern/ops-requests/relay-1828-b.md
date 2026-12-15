# 운영 요청 양식·후속 조치 목록 (2026-12-15 18:28 릴레이 T3)

`govern/ops-requests/*.json` 운영 요청을 새로 만들거나 후속 조치할 때 쓰는
양식과, 현재 등록된 요청의 상태를 한곳에 정리한다. 근거는 이 저장소의
실제 파일과 코드다. 확인 못 한 항목은 "미확인"으로 남긴다.

## 1. 운영 요청 파일 양식 (실제 스키마)

등록된 두 파일(`20261215-relay.json`, `20261215-relay2.json`)과
`scripts/agent_aggregate.py`의 `open_ops_pr`가 만드는 payload가 공통으로
쓰는 형태다.

```json
{
 "version": 1,
 "source": "relay-audit-followup",
 "generated": "2026-12-15",
 "actions": [
  {
   "kind": "fleet_deep_check",
   "title": "[감사] 한 줄 제목",
   "severity": "warn",
   "source": "relay-audit-followup",
   "prompt": "수행자가 그대로 실행할 수 있는 지시. 비밀값 금지, allowed_paths 준수.",
   "items": [
    {"item": "항목 이름", "detail": "근거·재현 방법·미확인 범위"}
   ]
  }
 ]
}
```

- 파일 위치: `govern/ops-requests/<YYYYMMDD>-<구분>.json`
  (`open_ops_pr`는 `<YYYYMMDD>-<HHMM>.json`으로 자동 생성한다.)
- `kind`는 수거 쪽이 아는 종류만 쓴다. 현재 등록된 종류:
  `fleet_deep_check`, `gate_report`, `ui_polish`, `stability_perf_audit`.
- `prompt`에는 실측 방법과 금지선(비밀값·유료·파괴 작업 금지)을 함께 적는다.
- `detail`에는 확인한 사실과 미확인 범위를 구분해 적는다.
  실측 없이 "해결"로 쓰지 않는다.
- 비밀값은 값 대신 이름만 언급한다. 이 양식에도 값을 넣지 않는다.

## 2. 전달 경로 (코드 기준)

1. 요청 JSON을 `govern/ops-requests/`에 커밋한다.
2. `open_ops_pr` 경로는 auto-govern 라벨 PR을 열고,
   `docs/audit/<stamp>.md` 감사 문서를 함께 올린다.
   이미 열린 auto-govern PR이 있으면 새로 만들지 않고 건너뛴다.
3. 서버 쪽 `governor_sync`가 PR을 읽어 검증 후 task_runner 개선 큐에 넣는다.
   (서버 쪽 동작은 이 저장소에서 미확인 — 코드 주석·PR 본문 기준.)

## 3. 현재 등록된 후속 조치 (2026-12-15 기준)

| 파일 | kind | 제목 | 상태 |
|---|---|---|---|
| `20261215-relay.json` | fleet_deep_check | TLS 만료 D-14 경고 실측 확인 | 등록됨, 착지 미확인 |
| `20261215-relay.json` | gate_report | npm audit unparsed 분리 | 등록됨, 착지 미확인 |
| `20261215-relay2.json` | ui_polish | UI 모바일 겹침·접근성 실측 | 등록됨, 착지 미확인 |
| `20261215-relay2.json` | stability_perf_audit | 테스트 커버리지 % 재측정 | 등록됨, 착지 미확인 |

- `docs/audit/20261215-relay-followup.md` 실측 기록상 TLS D-14 판정과
  gitleaks·pip-audit·npm audit unparsed 분리는 로컬 코드에 들어갔으나
  전부 업로드 pending이다. PR 병합 확인 전까지 위 표의 상태를
  "해결"로 바꾸지 않는다.
- 커버리지 %는 아직 미측정이다. 추정 %를 적지 않는다.
- UI 모바일 겹침·접근성은 뷰포트 실측 전이라 미확인이다.

## 4. 후속 조치 체크리스트

새 요청을 등록하거나 기존 요청을 닫을 때 순서대로 확인한다.

- [ ] 같은 `kind`·같은 항목의 열린 요청이 이미 있는지
      `govern/ops-requests/*.json`에서 먼저 찾는다 (중복 등록 방지).
- [ ] `prompt`만 읽고 수행할 수 있는지 확인한다. 실측 방법,
      경계 케이스, 금지선이 빠져 있으면 보완한다.
- [ ] 수행 후에는 실측 수치(명령과 출력 핵심)를 남긴다.
      예: 이 문서 작성 시점 로컬 기준선은
      `PYTHONPATH=scripts python -m pytest tests -q --ignore=tests/test_e2e.py`
      → 89 passed.
- [ ] 업로드·PR 제출은 착지가 아니다. 병합·반영을 확인한 뒤에만
      상태를 "해결"로 바꾼다.
- [ ] 상위 점수·%는 재측정한 값만 적는다. 재측정 못 했으면 비워 둔다.
- [ ] 닫은 요청은 삭제하지 말고, 후속 문서에 근거와 함께 기록을 남긴다
      (Add-Only 원칙).

## 5. 원칙

- pending 패치는 착지 완료가 아니다.
- 비밀값 금지, 유료·파괴 작업 금지, allowed_paths 밖 수정 금지.
- 확인한 것과 추측을 구분한다. 추측은 "(추측)"으로 표시한다.
