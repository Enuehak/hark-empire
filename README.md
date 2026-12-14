# hark-empire — on-demand GitHub Actions departments

Every department workflow is `workflow_dispatch` only: no keep-alive, no polling, no mining. `auto-coding-ui-agent.yml` and `cockroach-swarm.yml` also have scheduled runs. Department runs publish worker result artifacts (7-day retention) and a GitHub Actions job summary.

## 처음 5분

1. 저장소의 **Actions** 탭에서 workflow를 골라 **Run workflow**를 누릅니다.
2. 입력을 채우고 시작하세요. 예시 3개:
   - **정찰**: `targets`에 검색어 또는 수집할 URL을 한 줄씩, `task`에 선택적 지시를 입력합니다.
   - **QA**: `targets`에 점검 URL, `task`에 `expect: Welcome` 같은 기대 문구를 입력합니다. `targets`를 비우면 기본 QA 주소를 씁니다.
   - **모델 평가**: `targets`에 프롬프트를 한 줄씩, 필수 `base_url`, `model`과 제공자 허용량 이하의 `tokens_per_minute`를 지정합니다.
3. run의 **Summary**에서 요약을 보고 **Artifacts**에서 결과를 내려받습니다. 실패한 단계는 **Jobs** 로그에서 확인합니다. 일반 worker 결과 아티팩트는 7일 보관됩니다.

**필요한 시크릿:** 공개 URL/저장소를 쓰는 정찰·QA에는 없습니다. 모델 제공자가 인증을 요구하면 `LLM_API_KEY`, UI 또는 ops가 비공개 저장소를 복제할 때만 `EMPIRE_PAT`를 **Settings → Secrets and variables → Actions**에 등록하세요. 비밀값을 일반 입력이나 로그에 붙여 넣지 마세요.

| Workflow file | Department | 실제 실행 트리거 | 주요 입력 / 결과 위치 |
|---|---|---|---|
| [dept-research.yml](.github/workflows/dept-research.yml) | 정찰부 Research | 수동 | `targets` 검색어/URL, `task`; worker별 `out/` 아티팩트 |
| [dept-qa.yml](.github/workflows/dept-qa.yml) | QA부 E2E | 수동 | `targets` URL, `task` 기대 문구; QA 보고서/worker `out/` 아티팩트 |
| [dept-ui.yml](.github/workflows/dept-ui.yml) | UI부 | 수동 | URL 또는 저장소 URL(`#branch` 가능), `task`의 `/path`; worker별 `out/` |
| [dept-models.yml](.github/workflows/dept-models.yml) | 모델평가부 | 수동 | `targets` 프롬프트, 필수 `base_url`·`model`·`tokens_per_minute`; 필요 시 `LLM_API_KEY`; `out/` |
| [dept-ops.yml](.github/workflows/dept-ops.yml) | 보안·인프라부 | 수동 | URL/저장소/`self`; private clone만 `EMPIRE_PAT`; worker별 `out/` |
| [auto-coding-ui-agent.yml](.github/workflows/auto-coding-ui-agent.yml) | 자동 코딩 + UI | 2시간 예약 + 수동/서버 dispatch | `out/audit-report.json`, 검증된 패치/감사 요청 PR |
| [cockroach-swarm.yml](.github/workflows/cockroach-swarm.yml) | 병렬 스웜 | 4시간 예약 + 수동 dispatch | 집계 산출물 `docs/swarm-intel/` 및 `govern/ops-requests/` PR |
| [windows-worker.yml](.github/workflows/windows-worker.yml) | Windows 워커 | 수동 | 필수 `command`, `shell`(powershell/cmd), 선택 `task_id`·`timeout_minutes`; `windows-result-<task_id>` 아티팩트(`stdout.txt`, `stderr.txt`, `env.txt`, `result.json`, 실행 스크립트 포함) |

Optional secrets: `LLM_API_KEY` (models), `EMPIRE_PAT` (private repo clone in UI/ops). Private repo on GitHub Free: 2,000 Actions minutes/month (each job rounds up to whole minutes).

## 자율통치 루프 (auto-govern ↔ governor_sync)

`auto-coding-ui-agent.yml`은 정기/수동 실행으로 jake-agent 표면을 측정하고 `out/audit-report.json`을 남깁니다. 검증 통과 패치는 `auto-govern` 라벨 PR로, 감사 요청은 `govern/ops-requests/*.json` PR로 올라갑니다. 서버 `governor_sync.py`는 허용 경로를 검사하고 `matilda_gate` 100/100일 때만 반영하며 미달이면 롤백합니다. ops-request 종류는 `ui_polish`, `fleet_deep_check`, `stability_perf_audit`, `gate_report`입니다.

## Model rate limits

`dept-models` uses one worker for prompts and models. `tokens_per_minute` defaults to 8,000; the estimate is not the provider tokenizer or a quota guarantee. On HTTP 429, it retries at most twice, honors `Retry-After` up to 60 seconds or uses jittered backoff, and uploads partial results if it cannot continue.

## QA and UI setup

QA/UI cache pinned package downloads. Playwright installs matching Chromium and system dependencies separately. Actions shows setup and check steps; UI reports screenshot/Lighthouse timings per page.
