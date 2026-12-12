# M1 적용 계획 — 확보한 라이브러리 중 14개를 jakebot.v6.army 화면에 적용

상태: 계획(서버 미수정). 수치는 적용 후 기대값이며, 적용 뒤 1440x900·390x844 스크린샷과 대비 실측으로 확정한다.
토큰 기준: ink #070a11, 글자 #eef2ff/#b7c1d6/#7c8798/#5a6474, 반경 10/14/18/24/28, 이징 cubic-bezier(.22,1,.36,1).

| # | 라이브러리 (로컬 확보본) | 적용 위치 / 결함 | 클래스명 또는 컴포넌트 | 바뀌는 수치 |
|---|---|---|---|---|
| 1 | assistant-ui @assistant-ui/react 0.15.40 | 본문 컬럼·메시지·액션바 / F1·F3·F5 | `ThreadPrimitive.Root/Viewport`, `MessagePrimitive.Root`, `ActionBarPrimitive.Copy/Reload/Edit`, `.aui-thread-viewport` | 본문 폭 670px → max-width 960px (1920 기준 34.9% → 50.0%), 좌측 쏠림 → margin-inline auto 중앙 정렬 |
| 2 | react-resizable-panels 4.27.2 | 아티팩트 스플릿 패널 / F9 | `PanelGroup direction="horizontal"`, `Panel defaultSize={42} minSize={320px 환산}`, `PanelResizeHandle` | 패널 0건 → 데스크톱 42% (1920에서 806px, min 320px), 드래그 리사이저 8px 히트영역 |
| 3 | vaul 1.1.2 | 모바일 아티팩트 풀시트 / F9·F12 | `Drawer.Root` + `Drawer.Content className="fixed inset-0 z-50"` | 390x844에서 시트 390x844 풀스크린, safe-area-inset-bottom 패딩, 터치 타깃 44px 이상 |
| 4 | Shiki 4.6.1 | 코드블록 / F1(본문 가독성) | `codeToHtml({theme:'github-dark'})` + 줄번호 gutter + 복사 버튼, `pre{overflow-x:auto}` | 코드 가로스크롤을 블록 내부로 한정 → 페이지 가로스크롤 0px, 줄번호 12px/#5a6474 |
| 5 | Radix UI Primitives (react-dialog 1.3.4) + Floating UI 0.27.20 | 헤더 액션·툴팁·메뉴 / F10·F3 | `Dialog`, `DropdownMenu`, `Tooltip` + `useFloating({placement:'bottom-end'})` | 헤더 액션 2개 → 5개(검색·공유·내보내기·설정·더보기), 툴팁 지연 300ms, 포커스 링 2px iris |
| 6 | cmdk 1.1.1 | 사이드바 검색·명령 팔레트 / F2 | `Command.Dialog`, `Command.Input`, `Command.Group` (⌘K) | 테스트 대화 60여 개·중복 12건 → 검색으로 즉시 필터, 중복 제목은 날짜·모델 배지로 구분 |
| 7 | TanStack Virtual 3.14.34 | 사이드바 대화 목록 / F2 | `useVirtualizer({estimateSize:()=>56})` | 60개 행 중 화면 내 ~14개만 DOM 렌더, 행 높이 56px 고정, 스크롤 점프 0 |
| 8 | Lucide 1.90.0 (ISC) | 답변 액션·컴포저 보조 아이콘 / F3·F11 | `Copy, RotateCcw, Pencil, Paperclip, Mic, Globe` size 18, strokeWidth 1.75 | 아이콘 14px → 18px, 버튼 히트영역 32px → 44px, 색 #5a6474(≈2.4:1) → #b7c1d6(목표 4.6:1 이상, 실측 확정) |
| 9 | Tailwind CSS v4 4.3.5 + CVA 0.7.1 + tailwind-merge 3.7.3 | 전역 토큰·버튼 변형 / F6 | `@theme` 토큰 + `buttonVariants({variant:'primary'})`, `twMerge` | 전송 버튼 보라 #7c6cf7 제거 → 청록 액센트 단일화, 하드코딩 색 잔존 목표 0건 |
| 10 | Framer Motion (motion 15.0.2) | 히어로·메시지 등장·패널 전환 / F7·F8 | `motion.div initial/animate`, `AnimatePresence`, transition 240ms cubic-bezier(.22,1,.36,1) | 히어로 세로 사용률 45% → 72% (min-height 72vh), 성운 캔버스는 히어로 영역으로 한정하고 본문 뒤 전면 배치 제거 |
| 11 | sonner 2.0.8 | 상태 토스트 / F5 | `toast.success()` 단일 채널, 상태 라벨은 메시지당 1개만 렌더 | '완료' 라벨 중복 2개 → 1개, 토스트 3.5초 자동 소멸 |
| 12 | KaTeX 0.19.1 + Mermaid 12.4.1 | 본문 수식·다이어그램 / F1 | `katex.renderToString`, `mermaid.render` → SVG, 컨테이너 overflow-x auto | 수식·다이어그램이 본문 폭 960px 안에서 렌더, 넘치면 블록 내부 스크롤만 |
| 13 | axe-core 4.14.1 | 접근성 게이트 / F3·F4·F11·F12 | `axe.run(document, {runOnly:['wcag2aa']})` CI 체크 | 본문 대비 4.5:1 이상, 토큰 표기 11px 저대비 → 12.5px/#7c8798, 위반 0건일 때만 통과 |
| 14 | Origin UI / Cult UI / Magic UI (git clone, MIT) | 컴포저·빈 상태·히어로 장식 / F7·F11 | Origin UI textarea 패턴, Cult UI 빈 상태 카드, Magic UI `BorderBeam`(컴포저 포커스) | 컴포저 높이 56px → 64px, 포커스 링 2px, 보조 아이콘 14px → 18px (8번과 동일 수치) |

## 적용 순서 (PR 단위)
1. F1 본문 폭 960px + 중앙 정렬 (1번) — 첫 PR 후보.
2. F9 아티팩트 패널 (2+3번) — 데스크톱 42%/min 320px, 모바일 풀시트.
3. F3·F4·F11 대비·아이콘 (8+13번) — axe-core 게이트 동반.
4. F2 사이드바 (6+7번), F5·F6·F10 (5+9+11번), F7·F8 (10+14번), 코드/수식 (4+12번).

## 검증 기준 (적용 후 실측)
- 데스크톱 1440x900·모바일 390x844 스크린샷 전후 비교
- 페이지 가로스크롤 0px, 콘솔 에러 0, 터치 타깃 44px 이상, 본문 대비 4.5:1 이상
