# hark-empire — on-demand GitHub Actions departments

Every workflow is `workflow_dispatch` only: no schedules, no keep-alive, no polling, no mining.
Each run = 1 short `plan` job + 1–4 parallel workers (targets are split across them; max-parallel 4),
each with `timeout-minutes` (default 20, capped at 60), then exits. Results: `result.md` / `result.json`
artifact per worker (kept 7 days) + job summary.

| Workflow | Department | targets |
|---|---|---|
| dept-research.yml | 정찰부 Research | URLs to crawl or search queries (DuckDuckGo HTML) |
| dept-qa.yml | QA부 E2E | URLs (default https://023a228e.nip.io); task lines `expect: text` |
| dept-ui.yml | UI부 | repo URLs (`#branch`) or live URLs; task lines `/path` = pages |
| dept-models.yml | 모델평가부 | prompts (one per line); inputs base_url, model; secret LLM_API_KEY optional |
| dept-ops.yml | 보안·인프라부 | URLs (uptime/latency/TLS) or repo URLs / `self` (pip-audit, npm audit, gitleaks --redact, docker build) |

Optional secrets: `LLM_API_KEY` (models), `EMPIRE_PAT` (clone private repos in ui/ops).
Private repo on GitHub Free: 2,000 Actions minutes/month (each job rounds up to whole minutes).
