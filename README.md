# hark-empire — on-demand GitHub Actions departments

Every department workflow is `workflow_dispatch` only: no keep-alive, no polling, no mining. The exception is `auto-coding-ui-agent.yml`, which also runs on a 2-hour schedule — see [자동 코딩 + UI 에이전트](docs/AUTO-AGENT.md). Department runs create `result.md` / `result.json` artifacts per worker (7-day retention) and a job summary.

## 처음 5분

1. 저장소의 **Actions** 탭에서 실행할 workflow를 선택하고 **Run workflow**를 누릅니다. 부서별 workflow는 수동 실행이며, 예약 실행도 지원하는 workflow는 아래 표에 따로 적었습니다.
2. 입력 예시를 목적에 맞게 바꿔 실행하세요.
   - **정찰**: `targets`에 검색어 또는 수집할 URL을 한 줄씩 입력합니다. `task`는 추가 지시입니다.
   - **QA**: `targets`에 점검 URL을 입력하고 `task`에 `expect: Welcome`처럼 기대 문구를 적습니다. 비우면 기본 주소를 씁니다.
   - **모델 평가**: `targets`에 프롬프트를 한 줄씩, `base_url`과 `model`을 지정하고 `tokens_per_minute`를 제공자 한도 이하로 설정합니다.
3. 실행 목록에서 run의 **Summary**를 읽고 **Artifacts**에서 `result.md` / `result.json` 또는 아래 표에 적힌 보고서를 내려받습니다. 실패한 작업은 **Jobs**에서 단계별 로그를 확인하세요.

**필요한 시크릿:** 공개 URL/저장소만 쓰는 정찰·QA에는 필요 없습니다. 모델 제공자가 인증을 요구하면 `LLM_API_KEY`, UI 또는 ops가 비공개 저장소를 복제할 때만 `EMPIRE_PAT`를 **Settings → Secrets and variables → Actions**에 저장하세요. 시크릿을 일반 입력이나 로그에 붙여 넣지 마세요.

| Workflow file | Department | 실행 방식 | 주요 입력 / 산출물 |
|---|---|---|---|
| [dept-research.yml](.github/workflows/dept-research.yml) | 정찰부 Research | 수동 | `targets`의 검색어/URL, `task`; worker별 결과 아티팩트 |
| [dept-qa.yml](.github/workflows/dept-qa.yml) | QA부 E2E | 수동 | `targets` URL, `task`의 `expect: text`; QA 보고서/worker 아티팩트 |
| [dept-ui.yml](.github/workflows/dept-ui.yml) | UI부 | 수동 | URL 또는 저장소 URL(`#branch` 가능), `/path` 페이지; UI 결과 아티팩트 |
| [dept-models.yml](.github/workflows/dept-models.yml) | 모델평가부 | 수동 | `targets` 프롬프트, 필수 `base_url`·`model`·`tokens_per_minute`; 필요 시 `LLM_API_KEY` |
| [dept-ops.yml](.github/workflows/dept-ops.yml) | 보안·인프라부 | 수동 | URL/저장소/`self`; 비공개 저장소만 `EMPIRE_PAT`; worker 결과 아티팩트 |
| [auto-coding-ui-agent.yml](.github/workflows/auto-coding-ui-agent.yml) | 자동 코딩 + UI | 2시간 예약 + 수동/서버 실행 | 감사 `out/audit-report.json`, 검증된 패치/감사 요청 PR |
| [cockroach-swarm.yml](.github/workflows/cockroach-swarm.yml) | 병렬 스웜 | 4시간 예약 + 수동 실행 | 병렬 스웜; 집계 산출물 `docs/swarm-intel/` 및 `govern/ops-requests/` |
| [windows-worker.yml](.github/workflows/windows-worker.yml) | Windows 워커 | 수동 | 필수 `command`, `shell`(powershell/cmd), 선택 `task_id`·`timeout_minutes`; `windows-result-<task_id>` 아티팩트(`stdout.txt`, `stderr.txt`, `env.txt`, `result.json`, 실행 스크립트) |

Optional secrets: `LLM_API_KEY` (models), `EMPIRE_PAT` (private repo clone in UI/ops). Private repo on GitHub Free: 2,000 Actions minutes/month (each job rounds up to whole minutes).

## 자율통치 루프 (auto-govern ↔ governor_sync)

`auto-coding-ui-agent.yml`은 주기/수동 실행으로 jake-agent를 측정하고 `out/audit-report.json`을 남깁니다. 검증 통과 패치는 `auto-govern` 라벨 PR로, 감사 감점은 `govern/ops-requests/*.json` PR로 올라갑니다. 서버의 `governor_sync.py`는 허용 경로를 검사하고 `matilda_gate` 100/100일 때만 반영하며 미달이면 롤백합니다. ops-request 종류는 `ui_polish`, `fleet_deep_check`, `stability_perf_audit`, `gate_report`입니다.

## 릴레이·외부 AI 기여 규약

외부 AI가 고친 내용을 이 저장소에 넣는 길은 두 가지이고, 어느 쪽이든 **검증을 통과한 것만** PR이 됩니다.

**1) 업로드(푸시 권한이 없어도 됨)** — `POST https://jakebot.v6.army/relay/api/upload-patch` 로 패치 JSON(`files` 또는 `patch_diff`)을 올립니다. 서버 `auto_pr.py`가 **새 클론에서 기준선 vs 적용 후 전체 pytest**를 비교해 실패·회귀가 없을 때만 `relay/<task>-<slug>-<id>` 브랜치로 PR을 만듭니다.

- 업로드로 받아 주는 경로: `scripts/`, `tests/`, `docs/`, `README.md`, 그리고 `govern/`(문서 확장자 `.json .md .txt .yaml .yml` 만). 그 밖의 경로가 섞이면 `scope` 단계에서 거부됩니다.
- 열린 자동(`auto/improve-*`)·릴레이(`relay/*`) PR이 상한(`AUTO_PR_MAX_OPEN`, 기본 4·이 서버 8)에 닿으면 검증이 끝난 패치도 `pending`으로 기다립니다.
- **충돌(`mergeable=false`) PR은 상한 계산에서 빠집니다.** 그리고 자동·릴레이 브랜치가 24시간 넘게 충돌이면 사유 코멘트와 함께 자동으로 닫힙니다(올린 패치 파일은 대기열에 남으므로 최신 main 기준으로 다시 올리면 새로 검증합니다). 사람이 올린 `feat/*` 같은 브랜치는 나이와 무관하게 건드리지 않습니다.

**2) 직접 PR** — 푸시 권한이 있으면 바로 PR을 올리면 됩니다. 자동 반영 조건은 아래와 같습니다.

- 서버 `governor_sync.py`는 **`auto-govern` 라벨이 붙은 열린 PR**(드래프트 제외)만 읽습니다.
- 반영 경로: `scripts/`, `tests/`, `docs/`, `.github/ci/`, `govern/`, `README.md`. `.github/workflows/`는 자동 반영 대상이 아니고, PR 파일 수 상한은 40개입니다.
- `matilda_gate` **100/100**일 때만 확정하고, 한 항목이라도 깎이면 즉시 `git reset --hard`로 롤백합니다.
- 감사 프로브는 31개(23개 라이브 서비스·워커·도구 + 8개 모델·레지스트리)이고, 기준선은 `jakebot.v6.army`(Kortix v0.10.3)입니다.

**제출 전 점검**

1. 바뀐 파일이 위 허용 경로 안인지 확인
2. `python -m py_compile <바뀐 스크립트>` 통과
3. `PYTHONPATH=scripts pytest tests -q --ignore=tests/test_e2e.py` 로컬 통과 (기준선보다 통과 수가 줄면 거부됩니다)
4. PR 설명에 근거(통과 수, 실측 URL·수치)를 적고 `auto-govern` 라벨을 붙입니다


## Model rate limits

`dept-models` runs one worker for prompts and models. `tokens_per_minute` defaults to 8,000; the estimate is not the provider tokenizer or quota guarantee. On HTTP 429, the worker retries at most twice, honors `Retry-After` up to 60 seconds or uses jittered backoff, and uploads partial results if it cannot continue.

## QA and UI setup

QA/UI cache pinned package downloads. Playwright installs matching Chromium and system dependencies separately. Actions shows setup and check steps; UI reports screenshot/Lighthouse timings per page.

## 빠른 검증 (2010)

릴레이 패치를 제출하기 전에 아래 두 명령을 저장소 루트에서 그대로 실행합니다. 첫 명령은 e2e를 제외한 전체 테스트를 돌리고, 둘째 명령은 치명적인 문법·정의 오류만 빠르게 검사합니다.

```bash
PYTHONPATH=scripts ~/workspace/tools/venv/bin/python -m pytest tests -q --ignore=tests/test_e2e.py
~/workspace/tools/venv/bin/ruff check --isolated --select E9,F63,F7,F82 scripts tests
```

두 명령 모두 종료 코드 0이어야 합니다. 테스트 통과 수가 기준선(1052)보다 줄었거나 ruff가 오류를 보고하면 패치를 올리지 말고, 실패한 테스트 이름과 ruff 출력을 체크포인트에 그대로 기록합니다.
