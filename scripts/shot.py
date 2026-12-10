import sys
from playwright.sync_api import sync_playwright
url, base = sys.argv[1], sys.argv[2]
with sync_playwright() as p:
    b = p.chromium.launch()
    for name, vp in [("desktop", {"width": 1366, "height": 900}), ("mobile", {"width": 390, "height": 844})]:
        c = b.new_context(viewport=vp, ignore_https_errors=True); pg = c.new_page()
        pg.goto(url, wait_until="networkidle", timeout=45000); pg.screenshot(path=f"{base}_{name}.png", full_page=True); c.close()
    b.close()
