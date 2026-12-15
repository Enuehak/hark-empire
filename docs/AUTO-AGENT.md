# 자동 코딩 + UI 에이전트 (`auto-coding-ui-agent.yml`)

4시간마다(`0 */4 * * *`) 또는 손으로(`workflow_dispatch`) 돈다. 한 번의 실행은 **4개 병렬
잡 + 1개 종합 잡**이고, 끝나면 스스로 멈춘다 — 상시 데몬도, 폴링도, 빈 커밋도 없다.
모든 잡은 `timeout-minutes`로 잘리고, 같은 순간에 두 번 돌면 새 실행이 이전 실행을
취소한다(`concurrency.cancel-in-progress`).

| 잡 | 하는 일 | 산출물 |
|---|---|---|
| `desktop-ui` | Playwright 1440x900으로 홈 `/`, 채팅 `/workspace/chats/new`, `/models/workers`, `/mc/`를 실제로 열어 HTTP 상태·콘솔 오류·가로 스크롤·도크 겹침·캡션 대비 측정 | 스크린샷 + `ui-report.json` |
| `mobile-ui` | 같은 4면을 390x844(iPhone UA)로 | 스크린샷 + `ui-report.json` |
| `code-ai-agent` | `compileall`·`ruff`·단위테스트·저장소 불변식(워크플로가 없는 CI 파일을 참조하는지, README 표에 워크플로가 빠졌는지) → 두 벤더가 패치 초안 → 제3모델이 익명 심사·병합 → 경로/시크릿/문법/테스트 게이트 | `code-report.json`, 통과 시 `patch.json` |
| `api-probe` | 매니페스트 `.github/ci/agent-probes.json`의 **27개** 엔드포인트/모델(서비스 12 + 모델·레지스트리 15) 상태·지연·형태 확인 | `probe-report.json` |
| `aggregate` | 보고서 병합 → 패치 **재검증** → 통과분만 브랜치+PR → Matilda 100점 조회 → 라이브 UI 이슈를 jake-agent 무인 큐(`ui_polish`)로 | `final-report.json/md`, PR |

## 게이트와 수리 루프

AI가 만든 패치가 바로 PR이 되지는 않는다. `code-ai-agent`는 후보를 받은 뒤
① 경로 허용목록(`scripts/`, `tests/`, `.github/ci/`, `docs/`, `README.md` — 워크플로는 불가)
② 시크릿 패턴 스캔 ③ 문법 ④ `ruff --select E9,F63,F7,F82` ⑤ 기존 단위테스트
⑥ **패치가 추가·수정한 테스트 파일 자체**를 실제로 실행한다. 하나라도 실패하면 같은 모델에
실패 로그를 그대로 다시 주고 **한 번만** 고쳐 오게 한다. 그래도 실패하면 패치를 버리고
리포트에 실패 사유를 남긴다(PR 없음).

## 저장소 설정 (한 번만)

Settings → Actions → General → Workflow permissions에서
**Allow GitHub Actions to create and approve pull requests**가 켜져 있어야 `aggregate`가 PR을
만들 수 있다(2026-12-12 켬). 꺼져 있으면 run은 성공하지만 PR 단계만 실패로 기록된다.

## 실측 (2026-12-12, ubuntu-latest)

| 실행 | 구성 | 전체 | 데스크톱 | 모바일 | 코드 | 프로브 | 종합 |
|---|---|---|---|---|---|---|---|
| 1차(콜드 캐시) | full | 5m52s | 1m01s | 5m33s | 12s | 21s | 12s |
| 5차(웜 캐시) | full | **55s** | 36s | 31s | 12s | 19s | 11s |

UI 두 축 **100/100**, 엔드포인트·모델 **24/27 up**(중앙 462~638ms), 첫 PR `#3`은 common.py
단위테스트를 AI가 작성해 게이트를 통과한 사례다.

## 안전선

- **계정·저장소를 태우지 않는다.** 정기 주기는 4시간, 리포트는 Actions Summary와
  artifact로만 남기고, 커밋은 "검증을 통과한 실제 코드 개선"이 있을 때만 PR로 만든다.
  같은 에이전트 PR이 이미 열려 있으면 새로 만들지 않는다.
- **비밀 값은 저장소에 없다.** 워크플로는 `secrets.EXT_MCP_TOKEN` 하나만 참조하고,
  스크립트는 토큰을 로그·아티팩트에 쓰지 않는다. AI 추론은 Actions 기본
  `GITHUB_TOKEN`(models: read)으로 GitHub Models를 쓰므로 별도 키가 필요 없다.
- **라이브 서버는 직접 고치지 않는다.** live 변경이 필요하면 `/ext-mcp` 잠금·백업·문법
  게이트·Matilda 자동 롤백이 걸린 jake-agent 무인 큐에 등록하고, 서버가 자기 게이트로
  반영한다.
- **`.github/workflows/`는 에이전트가 건드릴 수 없다**(경로 게이트에서 거부). 생성된
  내용에 토큰·키 패턴이 보이면 그 파일은 버린다.

## 손으로 돌리기

```
gh workflow run auto-coding-ui-agent.yml -f task="tests/test_plan.py에 샤딩 단위테스트 추가"
gh run list --workflow auto-coding-ui-agent.yml -L 3
gh run view <run-id> --log-failed
```

`mode`로 범위를 줄일 수 있다: `audit`(UI 두 잡만), `code`(코딩·프로브만), `full`(기본).
`publish=false`면 패치를 검증만 하고 PR은 만들지 않는다.

## 로컬 실행

파이썬 3.12와 Playwright Chromium이 있으면 같은 스크립트가 그대로 돈다.

```
python -m pip install -r .github/ci/agent-requirements.txt
python -m playwright install chromium

UI_VIEWPORTS=desktop python scripts/agent_ui.py     # out/ui-report.json + out/screens/
python scripts/agent_code.py                        # 정적분석 + AI 패널
python scripts/agent_probe.py                       # 27개 프로브
PUBLISH=false python scripts/agent_aggregate.py     # 보고서만 (PR·큐 없이)
```

## 문제 해결

| 증상 | 확인할 것 |
|---|---|
| 패치가 PR로 안 열림 | 검증 게이트(문법·pytest·ruff) 중 하나라도 실패하면 PR을 열지 않는다. 집계 리포트의 실패 항목부터 본다 |
| 패치가 허용 경로 밖이라며 거부됨 | 쓸 수 있는 곳은 `scripts/`·`tests/`·`.github/ci/`·`docs/`·`README.md`뿐. 워크플로 파일은 항상 금지 |
| 감사 감점이 큐에 안 들어감 | ops-request 종류는 `ui_polish`·`fleet_deep_check`·`stability_perf_audit`·`gate_report` 네 가지뿐 |
| 서버 반영이 롤백됨 | `matilda_gate` 100/100 미달이면 자동 롤백이 정상 동작이다. 게이트 점수를 먼저 올린다 |
| 결과가 비어 있음 | 아티팩트 보관 기간(7일)이 지났거나 실행이 중간에 취소됐는지 확인 |

비밀값이 필요한 단계는 시크릿 이름만 문서에 적고, 값은 어디에도 적지 않는다.

## 제출 전 체크리스트

- [ ] `PYTHONPATH=scripts python -m pytest tests -q --ignore=tests/test_e2e.py` 전건 통과
- [ ] `ruff check --isolated --select E9,F63,F7,F82 scripts tests` 0건
- [ ] 변경 파일이 허용 경로(`scripts/`·`tests/`·`.github/ci/`·`docs/`·`README.md`) 안
- [ ] 비밀값·토큰·비밀번호가 패치에 없음 (이름만 언급)
- [ ] 새 경계 동작에는 테스트가 같이 있음
- [ ] `pending` 업로드를 완료라고 말하지 않음 — 검증·PR 확인 후에만 완료

## 로컬 검증 순서 (보강, relay-1757)

1. 최신 `main`에서 작업 브랜치를 만듭니다.
2. 수정 허용 경로(`allowed_paths`) 안에서만 Add-Only로 고칩니다.
3. `PYTHONPATH=scripts python3 -m pytest tests -q --ignore=tests/test_e2e.py` 로 전체 테스트를 돌립니다.
4. `ruff check --isolated --select E9,F63,F7,F82 scripts tests` 로 문법·미정의 이름을 검사합니다.
5. 통과한 뒤에만 패치를 제출하고, 제출이 pending이면 착지 완료라고 말하지 않습니다.

## 릴레이 사이클 운영 메모 (relay-1810)

- 사이클마다 최신 `main`을 다시 받아 기준선 pytest 수치를 먼저 실측합니다.
- 워커 패치는 태스크별로 병합한 뒤 전체 pytest와 ruff를 다시 돌리고 나서 제출합니다.
- 업로드 응답이 `pending`이면 착지 완료가 아닙니다. 서버 격리 검증과 PR 확인 후에만 완료라고 말합니다.
- `.github/` 경로는 업로드가 차단되므로 체크리스트류 문서는 `scripts/` 주석이나 `docs/`로 옮겨 제출합니다.

## 릴레이 워커 검증 절차 (2010)

릴레이 워커는 패치를 제출하기 전에 아래 순서로 자기 작업 폴더에서 검증합니다.

1. 허용 경로(`allowed_paths`) 안에서만 Add-Only로 추가하고, 기존 줄은 수정하지 않습니다.
2. 비밀값은 패치·문서·로그 어디에도 적지 않고, 필요하면 이름만 언급합니다.
3. 전체 테스트를 실행해 기준선과 비교합니다.

   ```
   PYTHONPATH=scripts ~/workspace/tools/venv/bin/python -m pytest tests -q --ignore=tests/test_e2e.py
   ```

4. 문법 오류와 미정의 이름을 검사합니다.

   ```
   ~/workspace/tools/venv/bin/ruff check --isolated --select E9,F63,F7,F82 scripts tests
   ```

5. 두 검사가 모두 통과한 뒤에만 커밋하고 패치를 만듭니다. 하나라도 실패하면 제출하지 않고 실패 내용을 체크포인트에 기록합니다.
6. 업로드 응답이 `pending`이면 착지 완료가 아니므로, 서버 검증과 PR 확인 전까지 완료라고 말하지 않습니다.
