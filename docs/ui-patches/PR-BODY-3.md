# PR 3호 — F5 상태 라벨 + F6 액센트 + F7 히어로 + F8 성운 + F10 헤더

## 실측 근거 (2026-12-12, https://jakebot.v6.army/ fetch 원본 파싱)
- F5: `dist/astra.min.js`에 '완료' 리터럴 7곳. duration이 없으면 `[data-testid="run-duration"]` pill과 `.tc-state`가 동시에 '완료', 도구 카드 헤더 `.st`와 각 행 '실행 · 완료', usage 없을 때 `.jn-meta` '답변 완료' 폴백이 겹친다.
- F6: 전송 버튼 `#8fa0ff→#6d7df2`, `--jn-accent:#8fa2ff`, `--hk-a:#7c8cff`, `--hk-a2:#a78bfa`, 민트·앰버·로즈까지 5계열 혼용. `#7c6cf7`은 라이브 0건.
- F7: `.jn-home{max-width:640px}`, 제목 42px/1.1, `.jn-grid{max-width:596px;margin-top:30px;gap:10px}`, 카드 66px(모바일 56px). 콘텐츠 약 260px/뷰 약 738px=35.2%(1440x900 계산).
- F8: `#jn-bg{position:fixed;z-index:0;opacity:.72}`. 본문 대비 자체는 양호하나 밝은 성운 구간에서 캡션 대비가 떨어질 수 있다.
- F10: `.jn-top-actions`에 `#livePill`, `#scrollBtn`(기본 숨김), `#exportBtn`, `#cmdBtn` 4개, 상시 노출 3개. 이름변경·공유·삭제·아티팩트 토글 없음.

## 패치 파일 (허용 경로만 사용, 로드 순서: tokens → F1/F9 → F5 → F6 → F7 → F8 → F10)
| 파일 | 대상 경로 | 내용 |
|---|---|---|
| 2026-12-12-f5-status-label.js | docs/ui-patches/2026-12-12-f5-status-label.js | 상태 문구 카드당 1곳, duration pill 조건 표시, aria-live |
| 2026-12-12-f5-status-label.css | docs/ui-patches/2026-12-12-f5-status-label.css | 상태별 색상, 중복 메타 숨김, sr-only live region |
| 2026-12-12-f6-accent-unify.css | docs/ui-patches/2026-12-12-f6-accent-unify.css | iris/live/mint/amber/rose/gold 역할 체계, 교체 매핑 주석 |
| 2026-12-12-f7-hero.css | docs/ui-patches/2026-12-12-f7-hero.css | 홈 880px, 그리드 840px, 카드 88px(모바일 72px) |
| 2026-12-12-f8-nebula.css | docs/ui-patches/2026-12-12-f8-nebula.css | 캔버스 opacity .38(모바일 .24), 본문 스크림, reduced-motion 숨김 |
| 2026-12-12-f10-header.css | docs/ui-patches/2026-12-12-f10-header.css | 헤더 액션 44px, 오버플로 메뉴, 모바일 접기 |
| 2026-12-12-f10-header.js | docs/ui-patches/2026-12-12-f10-header.js | 이름변경·공유·삭제·아티팩트 토글, 메뉴 키보드 |
| govern-ui-request-f5.json | govern/ui-requests/ui-2026-12-12-f5-status-label.json | F5 수정 요청 |
| govern-ui-request-f6.json | govern/ui-requests/ui-2026-12-12-f6-accent-unify.json | F6 수정 요청 |
| govern-ui-request-f7.json | govern/ui-requests/ui-2026-12-12-f7-hero.json | F7 수정 요청 |
| govern-ui-request-f8.json | govern/ui-requests/ui-2026-12-12-f8-nebula.json | F8 수정 요청 |
| govern-ui-request-f10.json | govern/ui-requests/ui-2026-12-12-f10-header.json | F10 수정 요청 |

허용 경로 확인: `scripts/ tests/ docs/ govern/ .github/ci/ README.md` 중 `docs/`·`govern/`만 사용. `.github/workflows/` 무수정.

## 통합 계약 (F10)
- 서버 저장이 필요하면 `window.JakeThread.rename/delete/share` 훅을 제공하거나 `jake:thread-rename/delete/share` 이벤트를 구독한다.
- 훅이 없으면 이름변경은 화면 제목만 바꾸고, 삭제는 실행하지 않은 채 통합 필요를 알린다. 가짜 성공으로 표시하지 않는다.
- 아티팩트 토글은 F9 `window.JakeArtifact.open/close`를 호출하고 마지막 `[data-assistant-turn]` 내용을 패널에 연다.

## 적용 후 기대 수치 (CSS/JS 값 계산 가능분만, 적용 후 실측으로 확정)
| 지표 | 전(실측) | 후(계산값) |
|---|---|---|
| 작업 카드 상태 라벨 | duration 없을 때 2곳 | 1곳 (.tc-state) |
| 도구 카드 상태 라벨 | 헤더 1 + 행마다 1 | 헤더 1곳 |
| 상태 어휘 | 완료/실행 중 중심 | 완료·실행 중·대기·실패 단일화 |
| 액센트 체계 | 5계열 혼용 | iris/live/mint/amber/rose/gold 역할 6종 |
| 액센트 텍스트 대비 | 계열별 상이 | ink 배경 6.26:1 이상 |
| 히어로 콘텐츠 1440x900 | 약 260px / 738px = 35.2% | 약 315px / 738px = 42.7% |
| 히어로 콘텐츠 390x844 | 약 345px / 692px = 49.9% | 약 407px / 676px = 60.2% |
| 성운 캔버스 opacity | .72 | .38, 모바일 .24, reduced-motion 숨김 |
| 캡션 대비 최악 조건 | 밝은 구간 미보장 | 순백 픽셀 가정에서도 4.97:1 |
| 헤더 액션 | 4개(상시 3개) | 기존 4개 + 이름변경·공유·아티팩트·삭제, 모바일은 아티팩트+메뉴 |
| 헤더 터치 타깃 | 32px, live pill 24px | 신규·기존 아이콘 44px |
| 페이지 가로스크롤 | 미측정 | 0px 목표 (적용 후 실측 필수) |
| 콘솔 에러 | 미측정 | 0 목표 (적용 후 실측 필수) |

## 게이트 로그 (제출 시 채움)
- [ ] 경로 허용: docs/ui-patches/, govern/ui-requests/만 포함
- [ ] 비밀값 0건: grep 결과 첨부
- [ ] ruff --select E9,F63,F7,F82: Python 파일 없음 → 해당 없음
- [ ] node --check 2026-12-12-f5-status-label.js, 2026-12-12-f10-header.js: 통과 로그 첨부
- [ ] JSON 5건 파싱 통과 로그 첨부
- [ ] 하드코딩 색상: tokens-unified.css 외 본문 0건 grep 첨부 (주석의 교체 매핑 제외)
- [ ] 미정의 CSS 변수 0건 확인 로그 첨부
- [ ] matilda_gate 100/100 (서버 governor_sync 판정, 미달 시 자동 롤백 인지)

## 전후 스크린샷 (서버 적용 후 촬영, 미첨부 시 완료 판정 금지)
- [ ] 데스크톱 1440x900 전 / 후 (상태 라벨 1곳·히어로·헤더 액션·아티팩트 토글)
- [ ] 모바일 390x844 전 / 후 (히어로·성운·오버플로 메뉴·safe-area)
- [ ] 가로스크롤 0px·콘솔 에러 0 측정 캡처

## 접근성
aria-label·aria-pressed·aria-haspopup/expanded/controls, 상태 변경 aria-live=polite, 포커스 링 2px, 메뉴 ArrowUp/Down·Home·End·Esc·Tab, 포커스 복원, prefers-reduced-motion 정지/성운 숨김, 터치 타깃 44px, 정보 텍스트 대비 4.5:1 이상.
