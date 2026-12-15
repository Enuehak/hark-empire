# 🪳 병렬 스웜 (cockroach-swarm)

20개 잡이 **동시에** 하나씩만 측정하고, 집계 잡이 그것을 한 장으로 모으는 GitHub Actions 스웜입니다.
4시간마다(`17 */4 * * *`) 또는 손으로(`gh workflow run cockroach-swarm.yml`) 돕니다.

## 하는 일

| # | 샤드 | 무엇을 재는가 | 뷰포트 |
|---|---|---|---|
| 1–4 | `ui-desktop-*` | 첫 화면 `/`, 새 대화 `/workspace/chats/new`, 워커 현황판 `/models/workers`, 마크 `/mc/` — HTTP 상태, 로드 시간, 표식 문구, 콘솔 오류, 가로 넘침, 스크린샷 | 1440×900 |
| 5–8 | `ui-mobile-*` | 같은 4페이지를 아이폰 뷰포트로 | 390×844 |
| 9 | `a11y-contrast` | WCAG 텍스트 대비(4페이지 × 2뷰포트). AA 4.5:1 미달 개수와 가장 약한 문구 | 둘 다 |
| 10 | `a11y-touch-targets` | 44px 미만 터치타깃(버튼·아이콘). 첫 화면에 보이는 것과 페이지 전체를 따로 센다 | 모바일 |
| 11–12 | `a11y-hscroll-*` | `scrollWidth > innerWidth` — 넘치는 픽셀과 범인 요소 | 데스크톱/모바일 |
| 13 | `perf-ttfb` | 공개 6엔드포인트 × 5회: DNS·연결·TLS·TTFB·총 시간 | – |
| 14 | `perf-vitals` | FCP·LCP·CLS(레이아웃 흔들림) 4페이지 × 2뷰포트 | 둘 다 |
| 15 | `quality-ruff` | `ruff` 하드오류(E9/F63/F7/F82)·스타일 권고 수, 구문 컴파일 | – |
| 16 | `quality-pytest` | 오프라인 테스트(네트워크 불필요) | – |
| 17 | `quality-secretscan` | 추적된 파일에서 토큰·키 패턴(값은 마스킹해서 보고), `.env`/`.pem` 추적 여부 | – |
| 18–19 | `intel-ai-trends`, `intel-ui-patterns` | **GitHub 공개 검색 API**로 AI 에이전트·UI/접근성 저장소 트렌드 수집 → `docs/swarm-intel/` | – |
| 20 | `probe-endpoints` | 공개 6엔드포인트 생존·JSON 형식: `/`, `/models/workers`, `/mc/`, `/models/api/conv/health`, `/models/api/unattended`, `/models/api/pulse` | – |

정의는 `.github/ci/swarm-matrix.json` 한 곳에 있습니다. `lanes` 입력으로 일부만 돌릴 수 있습니다.

```bash
gh workflow run cockroach-swarm.yml -f lanes="ui-mobile,contrast,probe"
gh workflow run cockroach-swarm.yml -f publish=false      # PR 없이 측정만
```

## 집계 (`swarm-aggregate`)

1. 20개 아티팩트(`swarm-<샤드>` → `shard-<샤드>.json`)를 모아 `out/swarm-report.md`·`out/swarm-summary.json`을 만든다.
2. 인텔 샤드 결과를 `docs/swarm-intel/<YYYYMMDD-HHMM>.md` 와 `docs/swarm-intel/latest.md` 로 합친다.
3. **오류 등급** 결함이 있으면 `govern/ops-requests/<YYYYMMDD-HHMM>.json` 을 만든다
   (task_runner가 실제로 실행하는 종류로만: `ui_polish` · `fleet_deep_check` · `stability_perf_audit` · `gate_report`).
   비밀값 의심 건은 자동 큐에 넣지 않는다 — 사람이 폐기·회전해야 한다.
4. `swarm/<stamp>` 브랜치에 그 두 파일만 커밋해 **`auto-govern` 라벨 PR**을 올린다.
   이미 열린 `auto-govern` PR이 있으면 건너뛴다(서버 `governor_sync`가 한 번에 하나만 수거하기 때문).
   본문·로그·아티팩트 어디에도 비밀값은 담지 않는다.

## 한도와 예절

- 무료 플랜 동시 잡 한도 **20**: 샤드 20개(`max-parallel: 20`) + 집계 1개(샤드가 끝난 뒤 시작). 계획 잡은 그 전에 끝난다.
  자동 코딩 에이전트(2시간 주기)와 겹치지 않도록 4시간 주기의 분을 `17`로 밀어 두었다.
- `fail-fast: false` — 한 샤드가 죽어도 나머지 19개는 계속 잰다.
- `concurrency: cockroach-swarm` + `cancel-in-progress` — 같은 스웜이 두 번 겹치지 않는다.
- **빨간불의 뜻**: 그 샤드가 *측정 자체를 못 했다*(브라우저 실행 실패, 페이지 무응답, 의존성 설치 실패).
  측정은 됐는데 값이 나쁜 것은 빨간불이 아니라 `findings`로 남고, 집계·PR·요약이 그것을 보고한다.
- 하는 일은 **공개 표면 GET·스크린샷과 공개 저장소 읽기**뿐이다. 로그인·쿠키·남의 AI 채팅창·한도 우회는 하지 않는다.
- 저장소에 쓰는 것은 집계 잡의 `docs/swarm-intel/`·`govern/ops-requests/` 두 곳뿐이고, 항상 PR을 거친다.

## 손으로 확인하기

```bash
# 샤드 하나를 로컬에서
python scripts/swarm.py shard --shard ui-mobile-mc --kind ui --page /mc/ --viewport mobile

# 이미 받은 샤드 결과로 집계만
python scripts/swarm.py aggregate --artifacts artifacts --publish false

# 어떤 샤드가 잡히는지
GITHUB_OUTPUT=/dev/stdout python scripts/swarm.py plan --lanes ""
```

측정 예산(넘으면 경고): 로드 3,000ms · TTFB 1,000ms · FCP/LCP 2,500ms · CLS 0.10 · 대비 AA 4.5:1 · 터치 44px.

## 문제 해결 (자주 막히는 곳)

| 증상 | 뜻 | 확인할 것 |
|---|---|---|
| 집계가 "샤드 결과가 없습니다"로 끝남 | 아티팩트 경로가 비었거나 `shard-*.json` 이름이 아님 | `--artifacts` 경로와 파일명, 샤드 잡이 실제로 끝났는지 |
| 같은 샤드가 집계에 한 번만 나옴 | 중복 샤드 id는 먼저 온 레코드만 유지(의도된 동작) | 샤드 이름이 겹치지 않는지 |
| 손상된 샤드 JSON이 조용히 빠짐 | 파싱 실패 레코드는 건너뜀 | 해당 샤드 로그에서 쓰기 중단 여부 |
| `failure_causes`에 other가 많음 | 실패 메시지가 timeout/network/selector 키워드에 안 걸림 | 샤드 `error` 문구를 구체적으로 (예: "timeout 30s") |
| plan이 count=20에서 멈춤 | 무료 플랜 동시 잡 한도 상한 | `--lanes`로 필요한 샤드만 골라 실행 |
| 빨간불인데 findings가 없음 | 측정 자체 실패 (값이 나쁜 게 아님) | 브라우저 설치·페이지 응답부터 확인 |

집계 결과의 `failure_causes`는 실패한 샤드만 센다. 성공 샤드의 error 문구는 세지 않는다.

## 집계 리포트 읽는 법

- `샤드 N/M 측정 완료`: M개 중 N개가 측정까지 끝났다. 나머지는 빨간불(측정 실패)이다.
- `failure_causes`: 실패 샤드 원인 집계. `other`가 많으면 샤드 error 문구를 구체적으로 적는다.
- 오류/경고 목록은 findings 기준이다. 측정은 됐지만 값이 나쁜 경우 여기에 남는다.
- 개선 큐로 보낸 항목은 `govern/ops-requests/` PR로 이어진다. 비밀값 관련 findings는 자동 큐에 넣지 않는다.

## 샤드 종류

| 종류 | 재는 것 |
|---|---|
| ui | 페이지 방문·스크린샷·콘솔 오류 |
| contrast | 텍스트 대비 (AA 4.5:1) |
| touch | 44px 미만 터치타깃 |
| hscroll | 가로 넘침 |
| ttfb / vitals | 응답 시간·웹 바이탈 |
| ruff / pytest | 코드 품질 게이트 |
| secrets | 비밀값 의심 패턴 (값은 마스킹) |
| intel | 공개 트렌드 수집 |
| probe | 엔드포인트 응답 확인 |

## 로컬에서 순서대로 쓰기 (보강)

`scripts/swarm.py`의 하위 명령은 `plan`·`shard`·`aggregate` 세 가지뿐이다.
로컬 확인은 보통 아래 순서로 한다.

1. **계획 확인** — 어떤 샤드가 잡히는지 먼저 본다. `plan`은 결과를
   `GITHUB_OUTPUT` 환경변수가 가리키는 파일에 쓰므로, 로컬에서는 그 변수를
   꼭 지정해야 한다(안 주면 파일 열기에서 실패한다).

   ```bash
   GITHUB_OUTPUT=/dev/stdout python scripts/swarm.py plan --lanes ""
   GITHUB_OUTPUT=/dev/stdout python scripts/swarm.py plan --lanes "ui-mobile,probe"
   ```

   `--lanes` 매칭 규칙: 쉼표·공백으로 나눈 각 토큰이 샤드 이름에
   부분 문자열로 들어가거나(대소문자 무시) 샤드 종류(`kind`)와 정확히
   같으면 잡힌다. 그래서 `ui-mobile`은 모바일 UI 샤드 4개가, `probe`는
   종류가 `probe`인 샤드가 잡힌다. 잡힌 샤드가 20개를 넘으면 앞에서
   20개까지만 남기고, 하나도 안 잡히면 종료 코드 1로 끝난다.
   샤드 정의 파일은 `--matrix`로 바꿀 수 있고 기본값은
   `.github/ci/swarm-matrix.json`이다. 각 항목에 `shard`·`kind` 문자열이
   없거나 모르는 `kind`가 있으면 계획 단계에서 1로 끝난다.

2. **샤드 하나 실행** — `--shard`(이름)와 `--kind`(종류)가 필수다.
   `--kind`로 고를 수 있는 값은 `contrast`·`hscroll`·`intel`·`probe`·
   `pytest`·`ruff`·`secrets`·`touch`·`ttfb`·`ui`·`vitals` 11가지다.

   ```bash
   python scripts/swarm.py shard --shard ui-mobile-mc --kind ui --page /mc/ --viewport mobile
   python scripts/swarm.py shard --shard intel-ai-trends --kind intel --topic ai
   ```

   - `--page` 기본값은 `/`, `--viewport` 기본값은 `desktop`이며
     `desktop`·`mobile`·`both` 중 하나다. 다만 `ui`·`hscroll` 종류에
     `both`를 주면 코드가 `desktop`으로 바꿔 실행한다. `contrast`·
     `touch`·`vitals`는 `--viewport` 값을 쓰지 않고 정해진 뷰포트로 잰다.
   - `--topic`은 `intel` 종류에서만 쓰이며 `ai`(기본값)·`ui` 둘뿐이다.
   - 끝나면 출력 폴더(기본 `out/`)에 `shard-<이름>.json`과
     `shard-<이름>.md`가 생기고, 같은 내용이 표준 출력에도 찍힌다.
   - 종료 코드: 측정을 마쳤으면 값이 나빠도 0, 측정 자체를 못 했으면
     (`ok`가 거짓) 1이다. 나쁜 값은 종료 코드가 아니라 결과 파일의
     `findings`에 남는다.

3. **집계** — 샤드 결과들을 한 장으로 모은다.

   ```bash
   python scripts/swarm.py aggregate --artifacts artifacts --publish false
   ```

   - `--artifacts` 기본값은 `artifacts`이며, 그 아래를 재귀 탐색해
     `shard-*.json`을 모은다. 여기에 출력 폴더(`out/`)의
     `shard-*.json`도 함께 읽으므로, 로컬에서 방금 돌린 샤드 결과도
     아티팩트 폴더로 옮기지 않아도 집계에 들어간다.
   - `--publish` 기본값은 환경변수 `PUBLISH`(없으면 `true`)다.
     `false`·`0`·`no`·빈 문자열 중 하나면 PR을 올리지 않고 측정·집계만
     한다. 로컬 확인에서는 `--publish false`를 붙이는 쪽이 안전하다.
   - 결과는 출력 폴더의 `swarm-report.md`·`swarm-summary.json`에 남는다.

### 환경변수

| 변수 | 기본값 | 뜻 |
|---|---|---|
| `SITE_BASE` | `https://jakebot.v6.army` | 측정 대상 주소. 다른 배포를 재려면 여기를 바꾼다 |
| `OUT_DIR` | `out` | 샤드·집계 결과 파일을 쓰는 폴더 |
| `REPO_ROOT` | 스크립트 상위 폴더 | 인텔·개선 큐 문서를 쓰는 저장소 루트 |
| `PUBLISH` | `true` | `aggregate --publish`를 안 줬을 때의 기본값 |
| `PR_LABEL` | `auto-govern` | 집계 PR에 붙일 라벨 |
| `GITHUB_TOKEN` / `GH_TOKEN` | 없음 | `intel` 샤드의 GitHub 검색용. 없어도 익명으로 시도하고, 토큰이 거부되면 익명으로 한 번 더 시도한다 |
| `GITHUB_OUTPUT` | 없음 | `plan` 결과를 쓸 파일. 로컬에서는 직접 지정해야 한다 |

비밀값은 환경변수로만 넘기고 문서·로그·결과 파일에 값을 적지 않는다.

## 실측 스냅샷 (보강, `e0b7050` 기준)

아래 수치는 이 커밋의 `.github/ci/swarm-matrix.json`과
`scripts/swarm.py`를 직접 읽고 `plan`을 실행해 확인한 값이다.
정의가 바뀌면 이 절부터 다시 재야 한다.

### 샤드 구성 실측

- 전체 샤드는 **20개**다. 종류별로는 `ui` 8개, `hscroll` 2개,
  `intel` 2개, 그리고 `contrast`·`touch`·`ttfb`·`vitals`·`ruff`·
  `pytest`·`secrets`·`probe`가 각 1개씩이다.
- 브라우저가 필요한 샤드(`"browser": true`)는 13개
  (`ui` 8 + `contrast` 1 + `touch` 1 + `hscroll` 2 + `vitals` 1)이고,
  나머지 7개(`ttfb`·`ruff`·`pytest`·`secrets`·`intel` 2·`probe`)는
  브라우저 없이 돈다. 로컬에서 브라우저 설치가 막혔을 때는 뒤쪽
  7개부터 확인하면 측정 자체는 이어갈 수 있다.
- 측정 대상 페이지는 코드의 `PAGES` 기준 4곳
  (`/`, `/workspace/chats/new`, `/models/workers`, `/mc/`)이고,
  생존 프로브(`PROBES`)는 6곳이다. 프로브 중 HTML 표식을 확인하는
  곳이 3곳(`/`, `/models/workers`, `/mc/`), JSON 형식을 확인하는
  곳이 3곳(`/models/api/conv/health`, `/models/api/unattended`,
  `/models/api/pulse`)이다.
- 뷰포트는 데스크톱 1440×900, 모바일 390×844 두 가지뿐이다.

### 예산 상수 실측 (기존 문서와 다른 값 주의)

`scripts/swarm.py` 상수 기준 현재 예산은 아래와 같다.
특히 **TTFB 예산은 2,000ms**로, 위쪽 "손으로 확인하기" 절에 적힌
1,000ms와 다르다. 러너가 미국에서 재는 왕복 지연을 감안한 값이라는
주석이 코드에 붙어 있으니, 경고를 해석할 때는 2,000ms를 기준으로 본다.

| 항목 | 코드 상수 | 값 |
|---|---|---|
| TTFB | `TTFB_BUDGET_MS` | 2,000ms |
| 전체 로드 | `TOTAL_BUDGET_MS` | 3,000ms |
| FCP / LCP | `FCP_BUDGET_MS` / `LCP_BUDGET_MS` | 각 2,500ms |
| CLS | `CLS_BUDGET` | 0.10 |
| 터치타깃 최소 | `TOUCH_MIN_PX` | 44px |
| 대비 AA (일반 / 큰 글자) | `CONTRAST_AA` / `CONTRAST_LARGE` | 4.5:1 / 3.0:1 |

### `plan` 실행 실측

로컬에서 실제로 돌려 확인한 결과다(종료 코드 모두 0).

```bash
GITHUB_OUTPUT=/tmp/plan.txt python scripts/swarm.py plan --lanes ""
# → count=20, 샤드 20개 전부

GITHUB_OUTPUT=/tmp/plan.txt python scripts/swarm.py plan --lanes "ui-mobile,probe"
# → count=5
#   ui-mobile-home, ui-mobile-chat, ui-mobile-workers,
#   ui-mobile-mc, probe-endpoints
```

`GITHUB_OUTPUT` 파일에는 `matrix=`(샤드 정의 JSON, `include` 배열),
`count=`(잡힌 샤드 수), `names=`(쉼표로 이은 샤드 이름) 세 줄이
쓰인다. 집계 숫자가 이상하면 샤드를 다시 돌리기 전에 이 세 줄로
계획 단계에서 몇 개가 잡혔는지부터 대조한다.

## 스웜 결과 확인 (2014)

스웜을 돌린 뒤에는 결과 숫자만 보지 말고, 계획 단계에서 잡힌 샤드 수와
실제로 끝난 샤드 이름이 서로 맞는지부터 대조한다. 계획이 어긋난 상태에서는
개별 샤드의 성공·실패를 해석해도 의미가 없다.

### 1. 계획 샤드 수 대조

```bash
GITHUB_OUTPUT=/tmp/plan.txt python scripts/swarm.py plan --lanes ""
grep -E '^(count|names)=' /tmp/plan.txt
```

- `count=` 값과 `names=`에 쉼표로 이어진 이름 개수가 같아야 한다.
- 전체 실행이면 위 실측 기준으로 샤드 20개가 잡힌다. 개수가 다르면
  `.github/ci/swarm-matrix.json` 정의가 바뀐 것이므로, 결과를 판정하기 전에
  이 문서의 실측 절부터 다시 재서 고친다.

일부 레인만 돌렸을 때는 같은 방식으로 확인한다.

```bash
GITHUB_OUTPUT=/tmp/plan.txt python scripts/swarm.py plan --lanes "ui-mobile,probe"
grep -E '^(count|names)=' /tmp/plan.txt
# 실측 기준: count=5
# names=ui-mobile-home,ui-mobile-chat,ui-mobile-workers,ui-mobile-mc,probe-endpoints
```

### 2. 실패 샤드 해석 순서

1. 브라우저가 필요한 샤드 13개가 한꺼번에 실패하면 개별 페이지 문제보다
   브라우저 설치·실행 환경 문제를 먼저 의심한다.
2. 브라우저 없이 도는 샤드 7개(`ttfb`·`ruff`·`pytest`·`secrets`·
   `intel` 2개·`probe`)만 따로 확인하면, 브라우저 환경이 막힌 상황에서도
   측정 자체는 이어갈 수 있다.
3. TTFB 경고는 옛 문서 값이 아니라 코드 상수 기준 2,000ms로 해석한다.

### 3. 로컬 검증 명령

문서나 코드를 고친 뒤에는 아래 두 명령이 모두 통과해야 결과를 확정한다.

```bash
PYTHONPATH=scripts ~/workspace/tools/venv/bin/python -m pytest tests -q --ignore=tests/test_e2e.py
~/workspace/tools/venv/bin/ruff check --isolated --select E9,F63,F7,F82 scripts tests
git diff --stat
git status --short
```

`git diff --stat`으로 변경 파일이 의도한 범위 안에 있는지 확인하고,
비밀값이 문서·로그·결과 파일에 들어가지 않았는지 마지막으로 점검한다.
