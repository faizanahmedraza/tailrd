"""Dev helper: print a tiny HTML page to PDF with Chromium and check the text layer."""

import io
import sys
from pathlib import Path

import pdfplumber
from playwright.sync_api import sync_playwright

out = Path(sys.argv[1] if len(sys.argv) > 1 else "chromium_check.pdf")
html = "<html><body style='font-family:Arial'><h1>Grüße aus München</h1><p>Größe, Äpfel, Öl, Übung, Straße €</p></body></html>"
with sync_playwright() as pw:
    browser = pw.chromium.launch()
    page = browser.new_page()
    page.set_content(html)
    pdf = page.pdf(format="A4", print_background=False)
    browser.close()
out.write_bytes(pdf)
with pdfplumber.open(io.BytesIO(pdf)) as doc:
    print("pages:", len(doc.pages), "| text:", doc.pages[0].extract_text())
