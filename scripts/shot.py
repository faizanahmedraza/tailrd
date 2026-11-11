"""Dev helper: screenshot a page at a given width. Usage: shot.py URL WIDTH OUT.png [selector]"""

import sys

from playwright.sync_api import sync_playwright

url, width, out = sys.argv[1], int(sys.argv[2]), sys.argv[3]
selector = sys.argv[4] if len(sys.argv) > 4 else None
with sync_playwright() as pw:
    browser = pw.chromium.launch()
    page = browser.new_page(viewport={"width": width, "height": 900})
    page.goto(url)
    page.wait_for_load_state("load")
    page.wait_for_timeout(1500)
    if selector:
        page.locator(selector).first.screenshot(path=out)
    else:
        page.screenshot(path=out, full_page=True)
    browser.close()
