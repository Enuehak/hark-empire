def screenshot_paths(base):
    """Return the desktop/mobile screenshot paths written for ``base``.

    Mirrors the naming below (``f"{base}_{name}.png"``) so callers can
    predict output files without duplicating the viewport names.
    """
    prefix = str(base).strip()
    if not prefix:
        raise ValueError("base must not be empty")
    return [f"{prefix}_desktop.png", f"{prefix}_mobile.png"]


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
    from common import load_for_capture
    from playwright.sync_api import sync_playwright

    argv = sys.argv if argv is None else argv
    url, base = argv[1], argv[2]
    with sync_playwright() as p:
        b = p.chromium.launch()
        for _name, vp, path in shot_plan(base):
            c = b.new_context(viewport=vp, ignore_https_errors=True)
            pg = c.new_page()
            load_for_capture(pg, url)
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


def viewport_orientation(viewport):
    """뷰포트 방향을 ``landscape``/``portrait``/``square`` 로 분류한다.

    width·height만 읽는 순수 함수로, 스크린샷 메타데이터 표시에 쓴다.
    소수 치수는 절삭하지 않고 그대로 비교하며, bool·0·음수·무한대·NaN은
    실제 뷰포트가 아니므로 ValueError로 거부한다.
    """
    raw_width, raw_height = viewport["width"], viewport["height"]
    if isinstance(raw_width, bool) or isinstance(raw_height, bool):
        raise ValueError("viewport width and height must be positive and finite")
    width = float(raw_width)
    height = float(raw_height)
    if not (0 < width < float("inf")) or not (0 < height < float("inf")):
        raise ValueError("viewport width and height must be positive and finite")
    if width > height:
        return "landscape"
    if height > width:
        return "portrait"
    return "square"


def viewport_aspect_ratio(viewport):
    """뷰포트의 가로/세로 비율을 소수점 4자리로 반올림해 반환한다.

    width·height만 읽는 순수 함수로, 스크린샷 비율 비교에 쓴다.
    height가 0이면 ZeroDivisionError가 난다.
    """
    return round(int(viewport["width"]) / int(viewport["height"]), 4)


def viewport_area(viewport):
    """뷰포트의 픽셀 면적(width*height)을 반환한다.

    width·height만 읽는 순수 함수로, 스크린샷 크기 비교·정렬에 쓴다.
    """
    return int(viewport["width"]) * int(viewport["height"])
