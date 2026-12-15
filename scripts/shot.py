import sys
from playwright.sync_api import sync_playwright
url, base = sys.argv[1], sys.argv[2]
with sync_playwright() as p:
    b = p.chromium.launch()
    for name, vp in [("desktop", {"width": 1366, "height": 900}), ("mobile", {"width": 390, "height": 844})]:
        c = b.new_context(viewport=vp, ignore_https_errors=True); pg = c.new_page()
        pg.goto(url, wait_until="networkidle", timeout=45000); pg.screenshot(path=f"{base}_{name}.png", full_page=True); c.close()
    b.close()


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
