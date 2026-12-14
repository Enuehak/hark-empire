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
| [windows-worker.yml](.github/workflows/windows-worker.yml) | Windows 워커 | workflow 파일의 `on` 설정 기준 | 상세 입력·결과는 run Summary/Artifacts 확인 |

Optional secrets: `LLM_API_KEY` (models), `EMPIRE_PAT` (private repo clone in UI/ops). Private repo on GitHub Free: 2,000 Actions minutes/month (each job rounds up to whole minutes).

## 자율통치 루프 (auto-govern ↔ governor_sync)

`auto-coding-ui-agent.yml`은 주기/수동 실행으로 jake-agent를 측정하고 `out/audit-report.json`을 남깁니다. 검증 통과 패치는 `auto-govern` 라벨 PR로, 감사 감점은 `govern/ops-requests/*.json` PR로 올라갑니다. 서버의 `governor_sync.py`는 허용 경로를 검사하고 `matilda_gate` 100/100일 때만 반영하며 미달이면 롤백합니다. ops-request 종류는 `ui_polish`, `fleet_deep_check`, `stability_perf_audit`, `gate_report`입니다.

## Model rate limits

`dept-models` runs one worker for prompts and models. `tokens_per_minute` defaults to 8,000; the estimate is not the provider tokenizer or quota guarantee. On HTTP 429, the worker retries at most twice, honors `Retry-After` up to 60 seconds or uses jittered backoff, and uploads partial results if it cannot continue.

## QA and UI setup

QA/UI cache pinned package downloads. Playwright installs matching Chromium and system dependencies separately. Actions shows setup and check steps; UI reports screenshot/Lighthouse timings per page.
