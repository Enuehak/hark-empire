# F9 아티팩트 패널 계약 검증 수정 노트 (2026-12-12)

점검표 `measurements/jakeartifact-contract-check.md`의 실패 2건 + 부분 항목을 고치고,
수정 diff 6건(+포인터 캡처 방어)을 `patches/` 원본에 적용해 하네스로 재검증했다.

## 하네스 결과 숫자

- 수정 전: **52/54 통과, 2 실패** (exit=1, `measurements/artifact-harness/run.log`)
- 수정 후: **54/54 통과, 0 실패** (exit=0, `measurements/artifact-harness/run-fixed.log`)
- 콘솔/window/jsdom 에러: 0건
- 정적 검사: `node --check` 통과 · 하드코딩 hex 0건(F9 JS/CSS) · 사용 변수 30개 중 미정의 0건
- 파일 크기: JS 8,080B · CSS 4,642B

하네스에서 옛 동작(버그)을 단언하던 테스트 4건은 수정된 계약 기준으로 갱신했다(총 54개 유지):
Home/End 기대값 교체, 1440px 실효 최소값(`aria-valuemin=22`) 단언 추가,
클립보드 폴백 피드백 단언, 재open 너비 유지 시 End 사용.
복사 테스트는 클립보드 내용이 원문과 정확히 일치하는지까지 강화했고,
Shiki `.line` 줄번호 CSS 존재를 기존 체크에 결합했다.

## 고친 항목 (전 → 후)

| # | 항목 | 전 | 후 |
|---|---|---|---|
| 1 | 중복 open 포커스 (실패) | 두 번째 open이 `lastFocus`를 닫기 버튼으로 덮어 close 후 포커스가 hidden 패널 내부에 잔류 | 패널이 닫혀 있을 때만 `lastFocus` 기록. close 복원 시 `isConnected`·패널 내부 여부 가드. 중복 open 후 close → 원래 버튼으로 복원 확인 |
| 2 | 모바일 너비 오염 (실패) | 390px에서 open하면 `setPct`의 320/390 클램프로 `aria-valuenow` 42→70, 데스크톱 복귀 시 패널 70% | 모바일(≤767px) open 시 `setPct` 생략. 모바일 open 후에도 42 유지 확인 |
| 3 | 삽입 위치 폴백 (부분) | `.jn-app` 없으면 body 끝에 붙어 `#modal` 뒤에 위치 | `.jn-main` 바로 다음 형제로 삽입. `.jn-app` 없어도 main 인접 유지 확인 |
| 4 | Home/End 관례 (부분) | Home=최대(70)·End=최소(20)로 ARIA 슬라이더 관례와 역전 | Home=최소·End=최대로 교체. Home=20, End=70 실측 |
| 5 | 실효 최소값 (부분) | 1440px에서 최소 도달점이 22%인데 `aria-valuemin=20` 광고 | `setPct`가 320px 클램프 반영 실효 최소값을 `aria-valuemin`에 동적 기록. 1440px에서 now=22·min=22 확인 |
| 6 | 복사 원문·폴백 (부분) | `innerText` 복사라 실제 브라우저에서 CSS counter 줄번호 혼입 가능, 클립보드 API 없으면 무반응 | `codeBlock`이 원문 보관(`lastRawCode`)해 그대로 복사(원문 정확 일치 확인). API 없거나 거부 시 임시 textarea + `execCommand('copy')` 폴백, 성공 시 "복사됨"·실패 시 "복사 실패" 피드백 |
| 7 | Shiki 줄번호 (부분) | Shiki 훅 경로의 `.line` span에 줄번호 CSS 미적용 | CSS 셀렉터를 `:is(.jn-line,.line)`로 확장해 양 경로 모두 counter 줄번호 적용 |
| 8 | 포인터 캡처 방어 | `setPointerCapture` 예외 시 드래그 핸들러 등록 전 중단 가능 | try/catch로 감싸 캡처 실패해도 move/up 동작 |

## govern JSON 갱신

`pr-ready/govern-ui-request-f9.json`에 수정 사실을 반영했다:
키보드 설명(Home 최소·End 70%), 포커스 복원 조건, 동적 `aria-valuemin`,
복사 원문·폴백, `contract_verification` 블록(54/54·로그 경로·수정 목록), 게이트 체크에 하네스 항목 추가.

## 남은 미검증 (하네스 범위 밖)

- 실제 브라우저 렌더 실측 px·페이지 가로스크롤·줄번호 복사 혼입은 이 환경에서 미검증
  (jsdom 스텁: matchMedia·setPointerCapture·innerText·clipboard·clientWidth).
  복사 원문 보관으로 줄번호 혼입 경로는 제거했으나 실브라우저 확인은 서버 적용 후 필요.
- 클립보드 폴백의 실제 복사 성공은 실브라우저에서 확인 필요
  (jsdom은 `execCommand` 미구현이라 하네스에서는 "복사 실패" 피드백 경로로 검증됨).
- 42% 기준이 `.jn-app` 전체 폭(사이드바 264px 포함)인 점은 점검표 부분 사유로 남아 있음 — 설계 의도 확인 필요.
