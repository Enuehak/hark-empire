# 모바일 390x844 safe-area·컴포저 겹침 수치 — 라이브 vs F12 패치

- 대상: 라이브 CSS 원본 `measurements/raw/` 전체 캐스케이드(hark-sky-17 → hark-sky-18 → hark-perf → dist/astra.min.css) + F12 패치 `patches/2026-12-12-f12-mobile.css`(+ 전제 토큰 `patches/tokens-unified.css`)
- 방법: CSS 값 실측 후 레이아웃 산술 계산. **브라우저 렌더 실측 아님.** 표기 구분: **실측**=CSS/HTML 원본 값, **계산**=실측값 산술, **가정**=기기 가정값.
- 전제: `viewport-fit=cover` 있음(실측, index.html). 라이브 CSS 전체에서 `env(safe-area-*)` **0건**(실측), `100vw` **0건**(실측).

## 가정값 (기기)

| 항목 | 값 | 구분 |
|---|---|---|
| 뷰포트 | 390x844 CSS px | 지시값 |
| 상단 safe-area (노치) | 47px | **가정** (iPhone 12/13/14 계열 세로) |
| 하단 safe-area (홈 인디케이터) | 34px | **가정** (동일 계열) |
| 좌우 safe-area | 0px | **가정** (세로) |
| 브라우저 크롬 | 없음 (전체화면/PWA 기준 844 전체 사용) | **가정**. Safari 주소창이 있으면 dvh가 줄어 아래 높이에서 그만큼 차감 |

## 구조 실측 (겹침 판정의 근거)

- `.jn-app{display:flex;height:100dvh}` / `.jn-main{flex:1;min-width:0;min-height:0;display:flex;flex-direction:column}` / `.jn-chat{flex:1;min-height:0}` / `.jn-view{flex:1;min-height:0;overflow-y:auto;overflow-x:hidden}` / `.jn-dockwrap{flex:none}` (전부 실측)
- 즉 컴포저는 fixed가 아니라 **flex 컬럼 하단 고정 영역**이다. 메시지 목록(`.jn-view`)과 컴포저(`.jn-dockwrap`)는 높이를 나눠 가지므로 **기하학적 겹침은 구조상 0px**이다(계산). 겹침 문제는 "메시지가 컴포저 밑에 깔리는가"가 아니라 "헤더/컴포저가 safe-area 안에 들어가는가"로 좁혀진다.
- 사이드바는 ≤1023px에서 `position:absolute;transform:translate(-100%)` 오프캔버스(실측). 닫힘 상태 x=-264~0.
- `html.hark *{box-sizing:border-box}`, `html.hark body{overflow:hidden}` (실측).

## 높이 구성 요소 (실측값 → 계산)

### 헤더 `.jn-top`
- 라이브: 모바일 `height:48px;padding:0 8px`, border-bottom 1px 포함(border-box). 아이콘 버튼 32px.
- F12: `min-height:calc(56px + var(--safe-top));padding-top:var(--safe-top)` → 가정값 대입 시 **103px** (47+56). 라이브 `height:48px`보다 min-height가 커서 103px로 확정(계산).

### 컴포저 `.jn-dockwrap` + 폼
실측 캐스케이드 주의: sky 레이어의 `!important` 규칙이 astra 모바일 규칙 일부를 이긴다.

| 요소 | 실측 최종값 | 근거 |
|---|---|---|
| dockwrap 패딩 (라이브 모바일) | `4px 12px 8px` | astra 후반 `@media(max-width:767px)` 블록이 앞 블록 `2px 12px 6px`를 덮음 |
| 폼 border | 1px 투명 (상하 합 2px) | sky-17-7 `form:has([data-slot=input-group]){border:1px solid transparent!important}` |
| `.jn-ta-wrap` 패딩 | `12px 14px 2px` | astra 모바일 |
| textarea | font-size 16px·line-height 1.5 (**sky-18-7 !important**가 astra 15px를 이김), min-height 28px, max-height 200px, padding 0 | 1줄 높이 = max(28, 16x1.5=24) = **28px**(계산). JS `B()`가 `height=min(scrollHeight,200)`으로 자동 확장 |
| `.jn-tools` 패딩 | `6px 10px 8px` (**sky-18-12 !important**가 astra 모바일 `2px 8px 7px`를 이김) | 상하 합 14px |
| 도구 버튼 높이 | 32px (**sky-18-8 !important**가 astra 모바일 28px를 이김) | |
| 전송 버튼 | 34px | astra `html.hark body #chatForm #sendBtn{34px!important}`가 sky 40px !important를 특이도로 이김 |
| 도구 줄 높이 | max(32,34)=34px | 계산 |
| 폼 높이 (1줄) | 2 + (12+28+2) + (6+34+8) = **92px** | 계산 |
| dockwrap 총높이 (1줄, 라이브) | 4 + 92 + 8 = **104px** | 계산 |
| dockwrap 총높이 (1줄, F12) | 4 + 92 + (8+34) = **138px** | 계산. F12 모바일 `padding-bottom:calc(8px + var(--safe-bottom))`, 좌우 `max(8px, safe)` |
| 조향 바 `.jn-steer.on` | +46px (패딩 5+5, border 2, 버튼 26, margin-bottom 8) | 실측→계산. 스트리밍 중에만 표시 |

textarea 줄 수별 (line-height 24px, JS 상한 200px):

| 입력 | textarea | 폼 | dock 라이브 | dock F12 |
|---|---|---|---|---|
| 1줄 | 28px | 92px | 104px | 138px |
| 3줄 | 72px | 136px | 148px | 182px |
| 5줄 | 120px | 184px | 196px | 230px |
| 상한(9줄+) | 200px | 264px | 276px | 310px |

## 전후 비교표 (390x844, 가정 safe-area 47/34, 1줄 입력, 조향 바 없음)

| 항목 | 라이브 (패치 전) | F12 적용 후 | 구분 |
|---|---|---|---|
| 뷰포트 | 390x844 | 390x844 | 지시값 |
| 상단 safe-area | 47px, **미반영** | 47px, 헤더 패딩으로 반영 | 가정+실측 |
| 헤더 높이 | 48px (y 0~48) | 103px (y 0~103, 콘텐츠 y 47~102) | 계산 |
| 헤더와 노치 겹침 | **47px** — 헤더 거의 전체가 노치 구간, 아이콘(y 8~40)도 구간 안. 노치 아래 남는 헤더는 1px | **0px** — 콘텐츠가 47px 아래에서 시작 | 계산 |
| 메시지 목록 가용 높이 `.jn-view` | 844-48-104 = **692px** (y 48~740) | 844-103-138 = **603px** (y 103~706) | 계산 |
| 컴포저(dockwrap) 높이 | 104px (y 740~844) | 138px (y 706~844) | 계산 |
| 폼 높이 / 폼 하단 y | 92px / y=836 | 92px / y=802 | 계산 |
| 하단 safe-area | 34px (y 810~844), **미반영** | 34px, dock 하단 패딩 42px로 반영 | 가정+실측 |
| 컴포저 하단 오프셋 (폼 하단~뷰포트 하단) | 8px | 42px (8+34) | 계산 |
| 폼과 홈 인디케이터 구간 겹침 | **26px** (y 810~836) | **0px** (폼 하단 802, 구간 시작 810보다 8px 위) | 계산 |
| 전송 버튼 y / 구간 겹침 | y 793~827, 겹침 **17px** | y 759~793, 겹침 **0px** (17px 여유) | 계산 |
| 도구 버튼 y / 구간 겹침 | y 794~826, 겹침 **16px** | y 760~792, 겹침 **0px** | 계산 |
| 메시지-컴포저 겹침 | **0px** (flex 분리) | **0px** (flex 분리 유지) | 계산 |
| 본문 `.jn-thread-inner` padding-bottom | 26px | 의도 60px(26+34)이나 **실효 26px** — 아래 결함 참조 | 실측+계산 |
| 본문 좌우 패딩 / 콘텐츠 폭 | 16px / 358px | 16px / 358px | 실측+계산 |
| 컴포저 좌우 패딩 / 폼 폭 | 12px / 366px | 8px / 374px | 계산 |
| 가로스크롤 유발 | `100vw` 0건, `.jn-view{overflow-x:hidden}`, body overflow hidden → 페이지 가로스크롤 **0px 계산**. 단 표·pre에 max-width/overflow 규칙이 없어 넓은 표·긴 코드는 목록 안에서 잘릴 수 있음(클리핑, 스크롤 아님) | 동일 + `html,body{max-width:100%;overflow-x:hidden}`, `.jn-app{overflow:hidden}` 보강. 표·pre 클리핑은 F12도 미해결 | 실측+계산 |

줄 수·조향 바 변형 시 메시지 목록 높이 (계산):

| 조건 | 라이브 | F12 |
|---|---|---|
| 1줄 | 692px | 603px |
| 3줄 | 648px | 559px |
| 5줄 | 600px | 511px |
| textarea 상한 | 520px | 431px |
| 1줄+조향 바 | 646px | 557px |

## 발견한 F12 결함 2건 (적용 전 수정 권장)

1. **본문 padding-bottom이 라이브 !important에 진다.** 라이브 최종 규칙은 `html.hark [data-testid=main-message-list] .jn-thread-inner{padding:14px 16px 26px!important}`인데, F12의 같은 셀렉터 규칙에는 `!important`가 없어 하단 패딩이 26px로 남는다(의도 60px). 메시지-컴포저 겹침은 flex 구조라 0px이므로 치명적이진 않지만, 마지막 메시지와 컴포저 사이 여백이 safe-area만큼 늘지 않는다. 수정안(제안): F12 해당 선언에 `!important` 추가.
2. **토큰 전제 의존.** F12는 `--dock-max`(960px)·`--side-w`(264px)를 tokens-unified.css에서 가져온다. 토큰 없이 F12만 로드하면 `max-width:var(--dock-max)`가 무효가 돼 dockwrap 폭 제한이 풀리고, 모바일 사이드바 `width:min(var(--side-w),…)`도 무효가 된다. 로드 순서 tokens → F12를 배포 조건으로 명시할 것. (모바일 dockwrap은 `max-width:100%` 재선언이 있어 폭 자체는 390px로 안전.)

참고: F11(44px 타깃)을 함께 적용하면 도구 줄이 34→44px로 늘어 dockwrap +10px, 메시지 목록 -10px가 된다(계산). F11의 `.jn-tools` 패딩은 sky !important(6px 10px 8px)에 져서 바뀌지 않는다.

## 미검증

- 실기기/브라우저 렌더에서 측정한 값이 아니다. 특히 textarea 1줄 높이(28px), 폼 border 1px, sky !important 승리 판정은 캐스케이드 계산이며, 렌더에서 ±수 px 오차 가능.
- Safari 주소창·키보드 상승 시 dvh 변화, 실제 노치 기기에서의 safe-area 실값은 미측정. 적용 후 390x844 실기기 또는 에뮬레이션으로 헤더 y, 폼 하단 y, 가로스크롤 0px를 확인할 것.
