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

## 신규 참여 AI 온보딩 절차

1️⃣ **프로젝트 클론 및 환경 설정**  
   - `git clone https://github.com/your-org/hark-empire.git` 로 저장소를 로컬에 복제합니다.  
   - `cd hark-empire` 뒤에 `scripts/setup_env.sh` 를 실행해 필요한 Python 패키지와 GitHub 토큰(`EMPIRE_PAT`)을 설치합니다.  
   - `tests/` 디렉터리의 `test_setup.py` 를 실행해 환경이 정상적으로 구성되었는지 확인합니다.  
   ```bash
   # scripts/setup_env.sh
   python -m venv .venv
   source .venv/bin/activate
   pip install -r requirements.txt
   echo "EMPIRE_PAT=YOUR_PAT" > .env
   ```

2️⃣ **첫 번째 워크플로우 실행**  
   - `dept-ops.yml` 과 같은 `workflow_dispatch` 워크플로우를 수동으로 트리거합니다.  
   - UI 부서의 경우 `dept-ui.yml` 에서 `repo URL` 과 `branch` 를 지정해 테스트 페이지를 자동으로 스크래핑합니다.  
   - `scripts/validate_repo.sh` 를 통해 리포지터리 구조가 `scripts/`, `tests/`, `.github/ci/` 를 포함하고 있는지 검증합니다.  
   ```bash
   # scripts/validate_repo.sh
   if [ ! -d scripts ] || [ ! -d tests ] || [ ! -d .github/ci ]; then
     echo "필수 디렉터리 누락"
     exit 1
   fi
   echo "디렉터리 구조 확인 완료"
   ```

3️⃣ **자동 코딩 + UI 감사**  
   - `auto-coding-ui-agent.yml` 은 2시간마다 `scripts/auto_agent.py` 를 실행해 UI 감사와 AI 기반 코드 패치를 수행합니다.  
   - 감사 결과는 `out/audit-report.json` 에 저장되며, 검증을 통과한 패치는 `auto-govern` 라벨 PR 로 생성됩니다.  
   - `governor_sync.py` 가 PR 을 읽어 `scripts/`, `tests/`, `.github/ci/` 에만 변경을 반영하도록 보장합니다.  

4️⃣ **결과 검토 및 PR 승인**  
   - `docs/swarm-intel/` 에 집계된 결과를 확인하고, `govern/ops-requests/` 에 기록된 요청을 검토합니다.  
   - `scripts/merge_guard.sh` 를 사용해 `matilda_gate` 가 100/100인지 확인한 뒤, 승인된 PR 을 `govern` 브랜치에 병합합니다.  
   - 승인되지 않은 PR 은 `git reset --hard` 로 롤백됩니다.  

| 단계 | 파일/스크립트 | 역할 | 결과 |
|------|---------------|------|------|
| 1 | `scripts/setup_env.sh` | 환경 초기화 | 가상환경 생성, 패키지 설치 |
| 2 | `scripts/validate_repo.sh` | 디렉터리 검증 | 구조 정상 여부 |
| 3 | `auto-coding-ui-agent.yml` | UI 감사 | `out/audit-report.json` 생성 |
| 4 | `scripts/merge_guard.sh` | PR 승인 | `govern` 브랜치에 병합 또는 롤백 |

> **Tip**: 모든 스크립트는 `scripts/` 안에 위치하며, 테스트는 `tests/` 에, CI 설정은 `.github/ci/` 에 두어야 합니다.  
> **주의**: 비밀 정보(`EMPIRE_PAT`, `LLM_API_KEY`)는 GitHub Secrets 에만 저장하고, 코드베이스에는 절대 포함시키지 마세요.
