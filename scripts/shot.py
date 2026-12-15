import sys

VIEWPORTS = (
    ("desktop", {"width": 1366, "height": 900}),
    ("mobile", {"width": 390, "height": 844}),
)


def shot_plan(base):
    """Return the screenshot plan for *base* without touching a browser.

    Each entry is ``(name, viewport, path)`` where ``path`` follows the
    historical ``{base}_{name}.png`` naming. Viewport dicts are copies, so
    callers may mutate them without affecting later plans.
    """
    return [
        (name, dict(viewport), f"{base}_{name}.png")
        for name, viewport in VIEWPORTS
    ]


def main(argv=None):
    from playwright.sync_api import sync_playwright

    argv = sys.argv if argv is None else argv
    url, base = argv[1], argv[2]
    with sync_playwright() as p:
        b = p.chromium.launch()
        for _name, vp, path in shot_plan(base):
            c = b.new_context(viewport=vp, ignore_https_errors=True)
            pg = c.new_page()
            pg.goto(url, wait_until="networkidle", timeout=45000)
            pg.screenshot(path=path, full_page=True)
            c.close()
        b.close()


if __name__ == "__main__":
    main()


def shot_filename(base, name, viewport=None):
    """스크린샷 파일명을 만든다.

    viewport를 주지 않으면 기존 규칙 ``f"{base}_{name}.png"`` 과 같고,
    주면 확장자 앞에 ``_{width}x{height}`` 를 붙인다. 부작용 없는 순수 함수다.
    """
    label = str(name).strip() or "shot"
    suffix = ""
    if viewport is not None:
        suffix = f"_{int(viewport['width'])}x{int(viewport['height'])}"
    return f"{base}_{label}{suffix}.png"


# --- 모바일 접근성·겹침 점검 체크리스트 (relay-1757 w7, .github 업로드 차단으로 이관) ---
# # 모바일 접근성·겹침 점검 체크리스트 (relay-1757)
#
# `scripts/agent_ui.py`(실제 코드 확인 기준)의 자동 점검 항목과, 자동 점검이
# 덮지 못해 사람이 직접 봐야 하는 항목을 구분해 정리한다. 자동 항목의 수치는
# 코드에 박힌 기준 그대로다. 기준을 바꿀 때는 이 문서와 코드를 함께 고친다.
#
# ## 자동 점검 (`scripts/agent_ui.py`)
#
# 실행 환경 변수: `SITE_BASE`(기본값은 코드 참조), `UI_VIEWPORTS`
# (`desktop`|`mobile`|`tablet`|`both`, 기본 `both`), `UI_PAGES`
# (`라벨|/경로` 한 줄씩), `OUT_DIR`(기본 `out`).
# 결과는 `out/ui-report.json`(`score`/`passed`/`issues`)과
# `out/ui-result.md`, 스크린샷은 `out/screens/`에 남는다.
# 종료 코드는 페이지가 빨간 상태여도 0이므로, 판정은 보고서 파일로 한다.
# 통과 기준은 점수 90점 이상이고 브라우저 오류가 없을 때다.
#
# - [ ] 뷰포트 3종 확인: 360×800(모바일), 768×900(태블릿), 1440×900(데스크톱).
#       `both`면 셋 다, `mobile`이면 360만, `tablet`이면 768만,
#       `desktop`이면 1440만 돈다. 모바일·태블릿은 터치 에뮬레이션과
#       iPhone Safari 사용자 에이전트로 연다.
# - [ ] 대상 페이지 4종: `/`(home), `/workspace/chats/new`(chat),
#       `/models/workers`(workers), `/mc/`(mc). 각 페이지 HTTP 200과
#       기대 마커 문자열 존재, 응답 3000ms 이내를 확인한다.
# - [ ] 가로 넘침 0px: `scrollWidth - innerWidth`가 0 이하여야 한다.
#       넘치면 원인 요소 상위 4개(`pre`/`code`/`svg` 내부 제외)를 기록한다.
# - [ ] 터치 타깃 44px 이상: 보이는 링크·버튼·입력·`role="button"` 등
#       조작 요소가 너비·높이 모두 44px 이상이어야 한다.
#       미달 요소는 태그·라벨·크기·위치와 함께 최대 100개까지 기록된다.
# - [ ] 조작 요소끼리 겹침 없음: 서로 포함 관계가 아닌 요소 쌍의 겹침이
#       가로·세로 각 4px 이상이고 면적 64px² 이상이면 실패로 기록한다.
# - [ ] 채팅 독(`#hkl-dock`) 겹침 없음: 헤더, 스티어(`#hkl-steer`, 켜진
#       상태일 때), 입력 폼, 마지막 어시스턴트 턴 액션, 스티어↔폼 겹침
#       면적이 모두 0이고, 독이 뷰포트 밖으로 나가지 않아야 한다.
# - [ ] 채팅 글자 대비 4.6:1 이상: 화면에 보이는 텍스트의 최소 대비를
#       재서 4.6 미만이면 가장 나쁜 텍스트 조각과 함께 기록한다.
#       (`pre`/`code`/`svg`/`textarea` 내부는 제외)
# - [ ] 콘솔 오류 0건: `console error`와 `pageerror`가 없어야 한다.
#       (리소스 로드 실패 메시지는 제외)
# - [ ] 스크린샷 확보: 페이지 수 × 뷰포트 수 이상 찍혀야 한다.
#       채팅은 실제 스레드가 있으면 그 화면도 추가로 찍는다.
#
# ## 수동 점검 (자동 점검이 덮지 못하는 것)
#
# 아래는 `agent_ui.py`가 재지 않는다. 모바일 실기기 또는 에뮬레이션에서
# 사람이 확인하고, 실패하면 이슈에 화면·폭·증상을 남긴다.
#
# - [ ] 스크린리더 라벨: 아이콘만 있는 버튼에 `aria-label`이 있는지 본다.
#       자동 점검은 라벨을 기록용으로만 읽고, 누락 자체는 실패로 잡지 않는다.
# - [ ] 키보드·스위치 탐색: 포커스 순서가 시각 순서와 맞고, 포커스 표시가
#       보이는지, 독·모달에 포커스가 갇히거나 사라지지 않는지 본다.
# - [ ] 확대 200%: 핀치 줌 또는 글자 크기 확대 시 가로 스크롤 없이 읽히고
#       버튼이 서로 겹치지 않는지 본다. (자동 점검은 고정 뷰포트만 본다)
# - [ ] 안전 영역: 노치·홈 인디케이터 영역에 입력창·독·하단 버튼이
#       가려지지 않는지 본다.
# - [ ] 가상 키보드: 입력창 포커스 시 키보드가 전송 버튼과 마지막 메시지를
#       가리지 않고, 화면이 튀지 않는지 본다.
# - [ ] 움직임 줄이기: `prefers-reduced-motion`에서 과한 애니메이션이
#       꺼지거나 줄어드는지 본다.
# - [ ] 상태 전달: 로딩·오류·완료 상태가 색상만이 아니라 텍스트로도
#       전달되는지 본다.
# - [ ] 스크롤 중 겹침: 스크롤 도중 고정 헤더·독이 본문 텍스트를 가리는
#       구간이 없는지, 맨 위·맨 아래에서 본문이 잘리지 않는지 본다.
#       (자동 점검은 로드 직후 정지 화면만 잰다)
#
# ## 기록 규칙
#
# - 실패 항목은 페이지·뷰포트 폭·측정 수치(넘침 px, 겹침 면적 px²,
#   대비 비율, 타깃 크기)를 함께 남긴다. 수치 없는 "겹쳐 보임"은 기록으로
#   치지 않는다.
# - 자동 점검 점수가 90점 이상이어도 수동 항목 실패가 있으면 통과로
#   말하지 않는다.
