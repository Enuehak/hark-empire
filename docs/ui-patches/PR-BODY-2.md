# PR 2호 — F2 사이드바 + F3·F4 대비 + F11 터치 타깃 + F12 모바일

## 실측 근거 (2026-12-12, https://jakebot.v6.army/ fetch 원본 파싱)
- F2: `POST /api/threads/search {archived:false, limit:60, offset:0}` 결과를 `#threads > li > a.jn-titem > span.t + span.d`로 렌더. 중복 제거·날짜 그룹 코드 없음.
- F3: `.jn-actions` opacity .62, 버튼 색상은 토큰 교체 전 값 기준 유효 대비 약 3.48:1, hover 7.51:1.
- F4: `.jn-meta` 10.5px, 모바일 10px, 대비 5.38:1.
- F11: `.jn-tool` 30px(모바일 28px), `.jn-send` 34px, `.jn-icon`·`.jn-actions button` 32px, `.jn-live` 24px.
- F12: `viewport-fit=cover`는 있으나 `env(safe-area-*)` 0건. `.jn-app`은 `height:100dvh`, 컴포저 `.jn-dockwrap`은 fixed가 아닌 flex 하단.

## 패치 파일 (허용 경로만 사용, 로드 순서: tokens → F1/F9 → F2 → F3·F4 → F11 → F12)
| 파일 | 대상 경로 | 내용 |
|---|---|---|
| 2026-12-12-f2-sidebar.css | docs/ui-patches/2026-12-12-f2-sidebar.css | 날짜 그룹, 중복 배지, 더 보기, 로딩/빈 상태 |
| 2026-12-12-f2-sidebar.js | docs/ui-patches/2026-12-12-f2-sidebar.js | 제목+날짜 중복 제거, 오늘/어제/이번 주/이전, 초기 30개·최대 60개 |
| 2026-12-12-f3-f4-contrast.css | docs/ui-patches/2026-12-12-f3-f4-contrast.css | 액션 opacity 제거, 대비 상향, 토큰 표기 12px |
| 2026-12-12-f11-targets.css | docs/ui-patches/2026-12-12-f11-targets.css | 컴포저·전송·헤더·액션·라이브 pill 44px |
| 2026-12-12-f12-mobile.css | docs/ui-patches/2026-12-12-f12-mobile.css | safe-area 4방향, 모바일 헤더/본문/컴포저 겹침 방지 |
| govern-ui-request-f2.json | govern/ui-requests/ui-2026-12-12-f2-sidebar.json | F2 수정 요청 |
| govern-ui-request-f3-f4.json | govern/ui-requests/ui-2026-12-12-f3-f4-contrast.json | F3·F4 수정 요청 |
| govern-ui-request-f11.json | govern/ui-requests/ui-2026-12-12-f11-targets.json | F11 수정 요청 |
| govern-ui-request-f12.json | govern/ui-requests/ui-2026-12-12-f12-mobile.json | F12 수정 요청 |

F2 JS 권장 로드 위치: `dist/astra.min.js`보다 먼저 로드하면 기존 `/api/threads/search` 응답의 `updated_at`을 복제본으로 읽어 정확한 날짜 그룹핑을 한다(추가 API 요청 없음). 늦게 로드되면 상대 날짜 라벨로 폴백하고 다음 목록 갱신부터 정확한 날짜를 쓴다.

허용 경로 확인: `scripts/ tests/ docs/ govern/ .github/ci/ README.md` 중 `docs/`·`govern/`만 사용. `.github/workflows/` 무수정.

## 적용 후 기대 수치 (CSS/JS 값 계산 가능분만, 적용 후 실측으로 확정)
| 지표 | 전(실측) | 후(계산값) |
|---|---|---|
| 사이드바 원본 상한 | API limit 60 | 유지, 중복 제거 후 대표 항목 최대 60 |
| 사이드바 초기 표시 | 최대 60개 한 번에 | 최대 30개, 더 보기로 최대 60개 |
| 중복 제목 | 같은 제목 반복 노출 | 같은 제목+같은 로컬 날짜 1개 + 개수 배지 |
| 날짜 그룹 | 없음 | 오늘 / 어제 / 이번 주(2~6일 전) / 이전 |
| 액션 대비 | 약 3.48:1 | 10.95:1, hover 17.71:1 |
| 토큰 표기 | 10.5px, 모바일 10px, 5.38:1 | 12px, 모바일 12px, 6.65:1 |
| 컴포저 도구 타깃 | 30px, 모바일 28px | 44px |
| 전송 버튼 | 34px | 44px |
| 헤더·액션 버튼 | 32px | 44px |
| 라이브 pill | 24px | 최소 44px |
| safe-area | 0방향 | 상·하·좌·우 4방향 |
| 모바일 헤더 | 48px | 최소 56px + safe-area-inset-top |
| 모바일 컴포저 하단 여백 | 6~12px | 8px + safe-area-inset-bottom |
| 페이지 가로스크롤 | 미측정 | 0px 목표 (적용 후 실측 필수) |
| 콘솔 에러 | 미측정 | 0 목표 (적용 후 실측 필수) |

## 게이트 로그 (제출 시 채움)
- [ ] 경로 허용: docs/ui-patches/, govern/ui-requests/만 포함
- [ ] 비밀값 0건: grep 결과 첨부
- [ ] ruff --select E9,F63,F7,F82: Python 파일 없음 → 해당 없음
- [ ] node --check 2026-12-12-f2-sidebar.js: 통과 로그 첨부
- [ ] JSON 4건 파싱 통과 로그 첨부
- [ ] 하드코딩 색상: tokens-unified.css 외 0건 grep 첨부
- [ ] matilda_gate 100/100 (서버 governor_sync 판정, 미달 시 자동 롤백 인지)

## 전후 스크린샷 (서버 적용 후 촬영, 미첨부 시 완료 판정 금지)
- [ ] 데스크톱 1440x900 전 / 후 (사이드바 그룹·중복 배지·액션 대비·44px 타깃)
- [ ] 모바일 390x844 전 / 후 (safe-area·컴포저 겹침·도구 줄 wrap)
- [ ] 가로스크롤 0px·콘솔 에러 0 측정 캡처

## 접근성
aria-label·aria-current·aria-expanded/aria-controls, 포커스 링 2px, 중복 제거 후 포커스 복원, 더 보기 후 첫 신규 항목 포커스, prefers-reduced-motion 정지, 터치 타깃 44px 이상, 정보 텍스트 대비 4.5:1 이상.
