# astra-fleet GitHub Actions 워커

`jakebot.v6.army`의 `astra-fleet` 작업 대기열(`https://jakebot.v6.army/fleet/v1/*`)을 잠깐 도와주는
**단명(ephemeral) 배치 워커**입니다. 상시 루프·스케줄 없이 `workflow_dispatch` 한 번에 작업을
claim → heartbeat → result 제출한 뒤 스스로 종료합니다(최대 5분, 대기 작업이 없으면 ~25초 만에 종료).

| 파일 | 역할 |
|---|---|
| `.github/workflows/astra-fleet-worker.yml` | 수동 dispatch 워크플로우 (`timeout-minutes: 5`, 우분투 3.12) |
| `.github/astra-fleet/worker_agent.py` | OpenShift/Hoody 워커와 같은 표준 `worker_agent` (66KB, 표준 라이브러리만) |
| `.github/astra-fleet/run_ephemeral_worker.py` | idle / 배치 완료 / 최대 런타임에 스스로 종료하는 런처 + OIDC 가입 |

## 인증 (저장소 Secret 불필요)

워크플로우는 `permissions: id-token: write`로 GitHub Actions OIDC JWT(`audience: astra-fleet`)를 받아
`POST https://jakebot.v6.army/fleet/v1/oidc-enroll`에 보내고, **실행 1회용 워커 토큰**을 회전 발급받습니다.
- `astra-fleet`은 서명(GitHub JWKS)·iss·aud·exp·repository(`Enuehak/hark-empire`)·ref(`refs/heads/main`)·
  workflow_ref(`.github/workflows/astra-fleet-worker.yml@refs/heads/main`)·event_name(`workflow_dispatch`)을 검증합니다.
- 대상 노드는 `github-runner-1` 하나로 고정이며, 각 실행이 이전 토큰을 즉시 무효화합니다.
- 저장소 Secret `FLEET_WORKER_TOKEN`이 있으면 OIDC보다 우선 사용됩니다(선택).

## 사용법

1. (처음 한 번) 서버에서 노드 등록: `fleet enroll github-runner-1 --caps light,crawl,github` → 코드를
   워커 토큰으로 교환해 두거나, 서버가 이미 등록한 `github-runner-1`을 쓰면 됩니다.
2. GitHub Actions 탭 → **astra-fleet 워커 (astra-fleet-worker)** → Run workflow
   (`node=github-runner-1`, `slots=4`, `caps=light,crawl,github`, `max_runtime_seconds=150`).
   CLI: `gh workflow run astra-fleet-worker.yml -R Enuehak/hark-empire -f note=내메모`
3. GitHub 러너에게만 보낼 작업은 `fleet enqueue ... --needs github` 로 넣습니다
   (다른 워커들은 `github` capability가 없어 건너뜁니다).
   예: `fleet enqueue --idem gh-demo-1 --kind echo --payload '{"hello":"gh"}' --needs github`

## 안전 수칙

- `workflow_dispatch` 전용(스케줄·push 트리거 없음), `timeout-minutes: 5`, 런처 자체도 `--max-runtime-seconds`로 종료.
- 토큰·OIDC JWT는 로그·산출물·저장소에 남기지 않습니다.
- 인바운드 포트 0개(HTTPS Pull 전용), 결과 2MB 캡, `attempt` 펜싱, SSRF 차단은 `worker_agent.py` 공통.
