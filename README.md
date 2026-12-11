# hark-empire — on-demand GitHub Actions departments

Every department workflow is `workflow_dispatch` only: no keep-alive, no polling, no mining.
The one exception is `auto-coding-ui-agent.yml`, which also runs on a 4-hour schedule — see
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
| auto-coding-ui-agent.yml | 자동 코딩 + UI | 4시간마다: desktop/mobile Playwright UI 감사 · 정적분석+AI 패치 · 27개 엔드포인트 프로브 → 검증 통과 패치만 PR |

Optional secrets: `LLM_API_KEY` (models), `EMPIRE_PAT` (clone private repos in ui/ops).
Private repo on GitHub Free: 2,000 Actions minutes/month (each job rounds up to whole minutes).

## Model rate limits

`dept-models` runs one worker for all prompts and models. GitHub Actions queues overlapping model runs in this repository. Each run uses one rolling 60-second token budget, configured by `tokens_per_minute` (default 8,000; lower it for a smaller provider allowance). The budget estimates prompt tokens from UTF-8 bytes plus framing and reserves the full maximum completion; it is not the provider's tokenizer or a quota guarantee. Budget state is per run and does not cover recent requests from a prior run, other repositories, or other clients sharing the provider quota.

On HTTP 429, the worker retries at most twice. It honors `Retry-After` up to 60 seconds, or uses jittered backoff if the header is missing or invalid. If the header calls for a longer wait or retries are exhausted, the worker stops sending requests and uploads its partial results.

## QA and UI setup

The QA and UI jobs cache package downloads using the pinned requirements and the UI npm lockfile. Playwright installs its matching Chromium and system dependencies in a separate step. GitHub Actions shows the setup and check steps separately; the UI report records screenshot and Lighthouse times per page without changing viewports or artifact paths.
