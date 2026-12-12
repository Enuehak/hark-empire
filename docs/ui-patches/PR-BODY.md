# PR 1호 — F1 본문 폭 + F9 아티팩트 스플릿 + 토큰 단일화

## 실측 근거 (2026-12-12, https://jakebot.v6.army/ fetch, HTTP 200)
- HTML 10,990B / `hark-sky-17.css`·`hark-sky-18.css`는 import 허브(35개 파일 합 69,729B) / `dist/astra.min.css` 42,655B
- 본문: `:root --jn-max:744px`, `html.hark [data-testid=main-message-list] .jn-thread-inner{max-width:744px!important;padding:26px 24px 34px!important}` (border-box, 내부 696px)
- 컴포저 `.jn-dockwrap` max-width 768px, 사이드바 `--jn-side:264px`
- 아티팩트 패널 0건 (HTML/CSS `artifact` 0건)
- 전송 버튼 실측 그라디언트 `#8fa0ff→#6d7df2` 34px (`#7c6cf7`는 라이브 0건), 액션 버튼 32px·컨테이너 opacity .62, `--jn-ink-3:#6d778d` 대비 4.41:1

## 패치 파일 (전부 허용 경로 `docs/ui-patches/`, 로드 순서: tokens → F1 → F9)
| 파일 | 대상 경로 | 내용 |
|---|---|---|
| tokens-unified.css | docs/ui-patches/tokens-unified.css | 토큰 한 벌 + 레거시 변수 별칭 + 하드코딩 교체 매핑 |
| 2026-12-12-f1-body-width.css | docs/ui-patches/2026-12-12-f1-body-width.css | 본문 744→960px, 컴포저 768→960px, 타깃 44px |
| 2026-12-12-f9-artifact-split.css | docs/ui-patches/2026-12-12-f9-artifact-split.css | 패널 42%(min 320px), 모바일 풀시트, 코드블록 |
| 2026-12-12-f9-artifact-split.js | docs/ui-patches/2026-12-12-f9-artifact-split.js | JakeArtifact.open/close, 리사이저 포인터+키보드, Shiki 훅 |
| token-table.md | docs/ui-patches/token-table.md | 토큰·대비비 표 |
| govern-ui-request-f1.json | govern/ui-requests/ui-2026-12-12-f1-body-width.json | F1 수정 요청 |
| govern-ui-request-f9.json | govern/ui-requests/ui-2026-12-12-f9-artifact-split.json | F9 수정 요청 |

허용 경로 확인: `scripts/ tests/ docs/ govern/ .github/ci/ README.md` 중 `docs/`·`govern/`만 사용. `.github/workflows/` 무수정.

## 적용 후 기대 수치 (CSS 값 계산 가능분만, 적용 후 실측으로 확정)
| 지표 | 전(실측) | 후(계산값) |
|---|---|---|
| 본문 외곽/내부 | 744px / 696px | 960px / 912px |
| 본문 점유율 1920 | 38.8% (내부 36.3%) | 50.0% |
| 1440 좌우 여백(메인 1176px) | 각 216px | 각 108px |
| 컴포저 max-width | 768px | 960px |
| 모바일 390 내부 폭 | — | 358px (패딩 16px×2) |
| 아티팩트 패널 | 0건 | 1건, 42% (1440→605px, 1920→806px, min 320px) |
| 터치 타깃 | 액션 32px·전송 34px | 44px |
| 캡션 대비 | 4.41:1 (#6d778d) | 6.65:1 (--text-caption) |
| 본문 대비 | — | 17.71:1 (--text-1 on --ink) |
| 페이지 가로스크롤 | 미측정 | 0px 목표 (적용 후 실측 필수) |
| 콘솔 에러 | 미측정 | 0 목표 (적용 후 실측 필수) |

## 게이트 로그 (제출 시 채움)
- [ ] 경로 허용: docs/ui-patches/, govern/ui-requests/ 만 포함
- [ ] 비밀값 0건: grep 결과 첨부
- [ ] ruff --select E9,F63,F7,F82: Python 파일 없음 → 해당 없음
- [ ] node --check 2026-12-12-f9-artifact-split.js: 통과 로그 첨부
- [ ] 하드코딩 색상: tokens-unified.css 외 0건 grep 첨부
- [ ] matilda_gate 100/100 (서버 governor_sync 판정, 미달 시 자동 롤백 인지)

## 전후 스크린샷 (서버 적용 후 촬영, 미첨부 시 완료 판정 금지)
- [ ] 데스크톱 1440x900 전 / 후 (본문 폭·패널 열림)
- [ ] 모바일 390x844 전 / 후 (풀시트·safe-area)
- [ ] 가로스크롤 0px·콘솔 에러 0 측정 캡처

## 접근성
aria-label·role=separator+aria-valuenow(20~70, 기본 42), 키보드 ←→↑↓/Home/End/Esc, 포커스 링 2px, 포커스 복원, prefers-reduced-motion 정지, 터치 44px, 본문 대비 4.5:1 이상.
