"""Dev helper: why does a page scroll sideways? Usage: find_overflow.py URL WIDTH"""

import sys

from playwright.sync_api import sync_playwright

url, width = sys.argv[1], int(sys.argv[2])
with sync_playwright() as pw:
    browser = pw.chromium.launch()
    page = browser.new_page(viewport={"width": width, "height": 800})
    page.goto(url)
    report = page.evaluate(
        """() => ({
            doc: document.documentElement.scrollWidth,
            body: document.body.scrollWidth,
            inner: window.innerWidth,
            inside: Array.from(document.querySelectorAll('body *'))
                .filter(e => e.scrollWidth > e.clientWidth + 1 && e.clientWidth > 0)
                .slice(0, 10).map(e => e.tagName + '.' + e.className + ' sw=' + e.scrollWidth + ' cw=' + e.clientWidth),
            wide: Array.from(document.querySelectorAll('body *'))
                .filter(e => e.getBoundingClientRect().width > window.innerWidth + 1)
                .slice(0, 10).map(e => e.tagName + '.' + e.className + ' w=' + Math.round(e.getBoundingClientRect().width)),
        })"""
    )
    print(report)
    browser.close()
