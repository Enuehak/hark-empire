# hark-empire — on-demand GitHub Actions departments

Every department workflow is `workflow_dispatch` only: no keep-alive, no polling, no mining. The one exception is `auto-coding-ui-agent.yml`, which also runs on a 2-hour schedule — see [자동 코딩 + UI 에이전트](docs/AUTO-AGENT.md). Each run = 1 short `plan` job + up to 4 parallel workers (one worker for models), each with `timeout-minutes` (default 20, capped at 60), then exits. Results: `result.md` / `result.json` artifact per worker (kept 7 days) + job summary.

## 처음 5분

1. GitHub에서 이 저장소의 **Actions** 탭을 열고 실행할 워크플로를 고른 뒤 **Run workflow**를 누릅니다.
2. 목적에 맞는 입력을 채우고 실행하세요. 예: **정찰**은 검색어를 한 줄씩, **QA**는 `base_url`과 `expect: Welcome` 같은 점검 줄을, **모델 평가**는 프롬프트를 한 줄씩 넣고 `base_url`, `model`을 지정합니다.
3. 실행 목록에서 run을 열어 **Summary**를 읽고, **Artifacts**에서 `result.md` / `result.json` 또는 보고서를 받습니다. 일반 부서 아티팩트는 7일 보관됩니다.

**필수 시크릿:** 공개 대상의 정찰·QA·UI에는 필요하지 않습니다. 모델 제공자가 인증을 요구하면 `LLM_API_KEY`, UI/ops가 비공개 저장소를 복제할 때만 `EMPIRE_PAT`를 **Settings → Secrets and variables → Actions**에 등록하세요. 입력이나 로그에 비밀값을 붙여 넣지 마세요.

| Workflow file | Department | 실행 방식 | 주요 입력 / 결과 |
|---|---|---|---|
| [dept-research.yml](.github/workflows/dept-research.yml) | 정찰부 Research | 수동 | 검색어 또는 수집할 URL |
| [dept-qa.yml](.github/workflows/dept-qa.yml) | QA부 E2E | 수동 | URL, `expect: text` 점검 줄 |
| [dept-ui.yml](.github/workflows/dept-ui.yml) | UI부 | 수동 | 라이브 URL 또는 저장소 URL, `/path` 페이지 줄 |
| [dept-models.yml](.github/workflows/dept-models.yml) | 모델평가부 | 수동 | 프롬프트, `base_url`, `model`; 필요 시 `LLM_API_KEY` |
| [dept-ops.yml](.github/workflows/dept-ops.yml) | 보안·인프라부 | 수동 | URL 또는 저장소/`self`; 비공개 저장소만 `EMPIRE_PAT` |
| [auto-coding-ui-agent.yml](.github/workflows/auto-coding-ui-agent.yml) | 자동 코딩 + UI | 2시간 예약 + 수동/서버 dispatch | 감사 `out/audit-report.json`, 검증 PR |
| [cockroach-swarm.yml](.github/workflows/cockroach-swarm.yml) | 병렬 스웜 | 4시간 예약 + 수동 dispatch | 20개 병렬 잡; `docs/swarm-intel/`, `govern/ops-requests/` PR |
| [windows-worker.yml](.github/workflows/windows-worker.yml) | Windows 워커 | 실제 `on` 설정 기준 | 상세 입력/산출물은 run Summary/Artifacts |

실패하면 run의 **Jobs**에서 실패 단계를 확인하세요. 민감한 값이 로그에 노출되면 복사하지 말고 secret을 교체하세요.

Optional secrets: `LLM_API_KEY` (models), `EMPIRE_PAT` (clone private repos in ui/ops).
Private repo on GitHub Free: 2,000 Actions minutes/month (each job rounds up to whole minutes).

## 자율통치 루프 (auto-govern ↔ governor_sync)

`auto-coding-ui-agent.yml`은 2시간마다(그리고 수동/서버 dispatch 시) jake-agent 표면을 실측하고 `out/audit-report.json`을 남긴다. 검증 통과 패치는 `auto-govern` 라벨 PR이 되고, 감사 감점은 `govern/ops-requests/*.json`으로 커밋되어 같은 라벨의 PR이 된다. 서버의 `governor_sync.py`는 허용 경로만 검사하고 `matilda_gate` 100/100일 때 반영하며 미달이면 롤백한다. ops-request는 `ui_polish`, `fleet_deep_check`, `stability_perf_audit`, `gate_report` 네 종류다.

## Model rate limits

`dept-models` runs one worker for all prompts and models. GitHub Actions queues overlapping model runs in this repository. Each run uses one rolling 60-second token budget, configured by `tokens_per_minute` (default 8,000); its estimate is not the provider tokenizer or a quota guarantee. On HTTP 429, the worker retries at most twice and honors `Retry-After` up to 60 seconds or uses jittered backoff. If waits are longer or retries are exhausted, it uploads partial results.

## QA and UI setup

QA/UI cache pinned package downloads; Playwright installs matching Chromium and system dependencies separately. Actions shows setup and check steps, and UI reports screenshot/Lighthouse times per page.
