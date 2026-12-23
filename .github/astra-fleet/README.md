# astra-fleet GitHub Actions 워커

`jakebot.v6.army`의 `astra-fleet` 작업 대기열(`https://jakebot.v6.army/fleet/v1/*`)을 잠깐 도와주는
**단명(ephemeral) 배치 워커**입니다. 상시 루프·스케줄 없이 `workflow_dispatch` 한 번에 작업을
claim → heartbeat → result 제출한 뒤 스스로 종료합니다(잡 timeout 10분, 대기 작업이 없으면
`max_idle_s`(기본 45초) 만에 종료).

**조건부 버스트(1~10대)**: `count` 입력(기본 1, 최대 10)으로 `matrix` 팬아웃을 한다. `count=1`이면
`node`(기본 `github-runner-1`), `count=2~10`이면 `github-runner-1`..`github-runner-<count>`가 각각
러너 1대씩 뜬다. 잡 `concurrency` 그룹은 `gha-worker-<slot>`로 슬롯별 직렬화한다.

| 파일 | 역할 |
|---|---|
| `.github/workflows/astra-fleet-worker.yml` | 수동 dispatch 워크플로우 (잡 timeout 10분, 우분투 3.12) |
| `.github/astra-fleet/worker_agent.py` | OpenShift/Hoody 워커와 같은 표준 `worker_agent` **v1.1.0** (159KB, 표준 라이브러리만) — echo/light/crawl + `extract`·`transform`·`verify`·`rss_sitemap`·`safe_eval_expr`·`sysinfo` |
| `.github/astra-fleet/run_ephemeral_worker.py` | idle / 배치 완료 / 최대 런타임에 스스로 종료하는 런처 + OIDC 가입 |
| `.github/astra-fleet/browser_click_pool.py` | 검증된 1 Chromium + N 격리 `BrowserContext` 풀 (sha256 `c4d7a992…`, 수정 없음) |
| `.github/astra-fleet/browser_safe_runner.py` | 브라우저 QA 모드 러너 — URL 정책(허용 호스트·SSRF/file:// 차단) + selftest + 허용 스모크 + JSON 요약 |

## 입력 (workflow_dispatch)

| 입력 | 기본 | 범위/비고 |
|---|---|---|
| `count` | `1` | `1..10` (정수, 밖이면 실패 — GitHub Actions 무료 동시 한도 20보다 훨씬 아래) |
| `node` | `github-runner-1` | `count=1` 일 때의 노드 이름 (`github-runner-1..10` OIDC 화이트리스트) |
| `slots` | `4` | `1..8` (범위 밖은 clamp) |
| `caps` | `light,crawl,github,extract,transform,verify,rss_sitemap,safe_eval_expr,sysinfo` | 쉼표 구분 capability 태그 |
| `max_runtime_seconds` | `150` | `30..240` (워커 자체 상한; 잡 timeout 은 10분) |
| `max_idle_s` | `45` | `3..180` (대기 작업이 없을 때 스스로 종료하기까지의 유휴 초) |
| `enable_browser` | `false` | `true` 면 안전 Chromium QA 모드 추가 실행 (기본 false → 순수 연산 버스트 ~15초) |
| `browser_workers` | `8` | `1..16` (동시 격리 BrowserContext 수, 상한 16; ubuntu-latest 4vCPU/16GB) |
| `note` | (빈 값) | run 이름에만 표시 |

## 인증 (저장소 Secret 불필요 · OIDC 전용)

워크플로우는 `permissions: id-token: write`로 GitHub Actions OIDC JWT(`audience: astra-fleet`)를 받아
`POST https://jakebot.v6.army/fleet/v1/oidc-enroll`에 보내고, **실행 1회용 워커 토큰**을 회전 발급받습니다.
새 PAT·하드코딩 시크릿은 없습니다(`FLEET_WORKER_TOKEN` secret 우회 경로도 제거 — 인증은 OIDC 하나뿐).
- `astra-fleet`은 서명(GitHub JWKS)·iss·aud·exp·repository(`Enuehak/hark-empire`)·ref(`refs/heads/main`)·
  workflow_ref(`.github/workflows/astra-fleet-worker.yml@refs/heads/main`)·event_name(`workflow_dispatch`)을 검증합니다.
- 허용 노드는 `github-runner-1`..`github-runner-10` 고정 화이트리스트이며, 서버에 미리 등록된 비폐기 워커만이고
  각 노드는 자기 실행의 토큰만 회전 발급합니다(다른 노드 토큰은 유지, 이전 토큰은 즉시 무효).
- OIDC 는 `refs/heads/main` 워크플로우에서만 통과하므로 변경은 `main` 에 있어야 합니다.

## 사용법

1. (처음 한 번) 서버에서 노드 등록: `fleet enroll github-runner-N --caps light,crawl,github` → 코드를
   워커 토큰으로 교환해 둡니다. 서버에는 `github-runner-1`..`github-runner-10`이 미리 등록돼 있습니다.
2. GitHub Actions 탭 → **astra-fleet 워커 (astra-fleet-worker)** → Run workflow
   또는 CLI: `gh workflow run astra-fleet-worker.yml -R Enuehak/hark-empire -f note=내메모`
   - 연산 버스트: `-f count=3 -f note=어려운작업` (슬롯 1·2·3이 `github-runner-1..3` 1대씩 띄워 병렬 소화)
   - 브라우저 QA 버스트: `-f enable_browser=true -f browser_workers=8 -f note=browser-qa`
3. GitHub 러너에게만 보낼 작업은 `fleet enqueue ... --needs github` 로 넣습니다
   (다른 워커들은 `github` capability가 없어 건너뜁니다). 새 kind 는 `--needs transform,github` 처럼
   필요한 capability 토큰을 함께 적습니다.
   예: `fleet enqueue --idem gh-demo-1 --kind sysinfo --payload '{}' --needs sysinfo,github`

## 안전 Chromium QA 모드 (`enable_browser=true`)

- `actions/cache@v4` 로 `~/.cache/ms-playwright` 를 Playwright 버전 키
  (`ms-playwright-<os>-<arch>-py312-pw<version>-chromium`)로 캐시한다. 첫 실행은 miss(다운로드),
  다음 실행부터 hit(설치 생략).
- 실행 내용: `browser_safe_runner.py --mode all` →
  1. **selftest** — 내장 127.0.0.1 합성 폼 서버에서 N 컨텍스트가 입력→선택→클릭→DOM 검증→
     쿠키/localStorage 격리 확인 (외부 네트워크 0).
  2. **smoke** — 허용된 `https://example.com/` 만 N 컨텍스트로 확인.
- 결과는 `browser_summary.json`(+원본 리포트)로 `gha-browser-summary-<node>-<run_id>-<attempt>`
  아티팩트에 7일 보관한다(토큰·시크릿 없음).

### URL 정책 (적용 범위: 브라우저 모드)

정적으로(DNS 포함) + 요청 시 Playwright route 가드로 이중 차단한다.

- **허용 호스트만**: 기본 `example.com` (서브도메인 포함). 자체 사이트 QA 는 로컬에서
  `python3 .github/astra-fleet/browser_safe_runner.py --mode run --tasks tasks.json --allow-hosts 내사이트.com`
  처럼 명시적 허용 호스트를 줄 때만 가능.
- **http/https 만**: `file://`, `data:`, `chrome:` 등 차단.
- **SSRF 차단**: 루프백·사설·링크로컬·메타데이터(169.254.169.254)·CGNAT(100.64/10)·ULA·멀티캐스트·
  예약 IP, IPv4-mapped IPv6, userinfo(`user:pass@host`), IP 리터럴/숫자 호스트, `localhost`·`*.local`·
  `*.internal`·`*.home.arpa`, DNS 응답이 사설 IP 인 경우까지 전부 거부.
- 대량 외부 스크래핑·자동 가입·캡차 우회 금지 — 브라우저 모드는 자체 테스트/허용 URL QA 전용.

## 안전 수칙

- `workflow_dispatch` 전용(스케줄·push 트리거 없음), 잡 `timeout-minutes: 10`, `count` 상한 10,
  `browser_workers` 상한 16, 런처 자체도 `--max-runtime-seconds` / `--idle-exit-seconds` 로 종료.
- 토큰·OIDC JWT는 로그·산출물·저장소에 남기지 않습니다.
- 인바운드 포트 0개(HTTPS Pull 전용), 결과 2MB 캡, `attempt` 펜싱, SSRF 차단은 `worker_agent.py` 공통.
