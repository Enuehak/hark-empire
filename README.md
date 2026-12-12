# hark-empire — on-demand GitHub Actions departments

Every department workflow is `workflow_dispatch` only: no keep-alive, no polling, no mining.
The one exception is `auto-coding-ui-agent.yml`, which also runs on a 2-hour schedule — see
[자동 코딩 + UI 에이전트](docs/AUTO-AGENT.md).
Each run = 1 short `plan` job + up to 4 parallel workers (one worker for models),
each with `timeout-minutes` (default 20, capped at 60), then exits. Results: `result.md` / `result.json`
artifact per worker (kept 7 days) + job summary.

| Workflow | Department | targets |
|---|---|---|
| dept-research.yml | 정찰부 Research | URLs to crawl or search queries (DuckDuckGo HTML) |
| dept-qa.yml | QA부 E2E | URLs (default https://023a228e.nip.io); task lines `expect: text` |
| dept-ui.yml | UI부 | repo URLs (`#branch`) or live URLs; task lines `/path` = pages |
| dept-models.yml | 모델평가부 | prompts (one per line); inputs base_url, model; secret LLM_API_KEY optional |
| dept-ops.yml | 보안·인프라부 | URLs (uptime/latency/TLS) or repo URLs / `self` (pip-audit, npm audit, gitleaks --redact, docker build) |
| auto-coding-ui-agent.yml | 자동 코딩 + UI | 2시간마다: desktop/mobile Playwright UI 감사 · repo-map 기반 다중 파일 AI 패치(+2회 수리 라운드) · 28개 프로브 · 블라인드 이종 AI 감사 → 검증 통과 패치/감사 요청만 `auto-govern` PR |
| cockroach-swarm.yml | 🪳 병렬 스웜 | 4시간마다: **20개 잡 동시** — 8개 UI 샤드, 대비·터치타깃·가로넘침 4개, TTFB·바이탈 2개, 코드품질 3개, 공개 트렌드 인텔 2개, 엔드포인트 프로브 1개 → 집계가 `docs/swarm-intel/`·`govern/ops-requests/` PR. 자세히: [병렬 스웜](docs/SWARM.md) |

Optional secrets: `LLM_API_KEY` (models), `EMPIRE_PAT` (clone private repos in ui/ops).
Private repo on GitHub Free: 2,000 Actions minutes/month (each job rounds up to whole minutes).

## 자율통치 루프 (auto-govern ↔ governor_sync)

`auto-coding-ui-agent.yml`은 2시간마다(그리고 수동/서버 dispatch 시) jake-agent 표면을
실측하고, 감사 결과를 `out/audit-report.json`에 남긴다. 검증을 통과한 코드 패치는
`auto-govern` 라벨 PR이 되고, 감사 감점은 `govern/ops-requests/*.json`으로 커밋되어 같은
라벨의 PR이 된다. 서버(`jake-agent`)의 `/opt/self-heal/governor_sync.py`는 그 라벨의 열린 PR만
읽어 허용 경로(`scripts/ tests/ docs/ .github/ci/ govern/ README.md`)를 백업·문법검사한 뒤
`matilda_gate` 100/100일 때만 미러 `/opt/hark-empire`의 `govern` 브랜치에 반영하고, 미달이면
즉시 `git reset --hard`로 롤백한다. ops-request는 `ui_polish`·`fleet_deep_check`·
`stability_perf_audit`·`gate_report` 네 종류로만 task_runner 큐에 들어간다(셸 입력 없음).
GitHub에는 어떤 비밀도 저장하지 않으며, cron 누락 시 서버가 `gh workflow run`으로 주기를 보장한다.

## Model rate limits

`dept-models` runs one worker for all prompts and models. GitHub Actions queues overlapping model runs in this repository. Each run uses one rolling 60-second token budget, configured by `tokens_per_minute` (default 8,000; lower it for a smaller provider allowance). The budget estimates prompt tokens from UTF-8 bytes plus framing and reserves the full maximum completion; it is not the provider's tokenizer or a quota guarantee. Budget state is per run and does not cover recent requests from a prior run, other repositories, or other clients sharing the provider quota.

On HTTP 429, the worker retries at most twice. It honors `Retry-After` up to 60 seconds, or uses jittered backoff if the header is missing or invalid. If the header calls for a longer wait or retries are exhausted, the worker stops sending requests and uploads its partial results.

## QA and UI setup

The QA and UI jobs cache package downloads using the pinned requirements and the UI npm lockfile. Playwright installs its matching Chromium and system dependencies in a separate step. GitHub Actions shows the setup and check steps separately; the UI report records screenshot and Lighthouse times per page without changing viewports or artifact paths.
