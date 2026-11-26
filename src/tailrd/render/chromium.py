"""Chromium (Playwright) PDF renderer. One browser is reused for all pages of a run."""

from __future__ import annotations

from types import TracebackType

from playwright.sync_api import Browser, Playwright, sync_playwright
from playwright.sync_api import Error as PlaywrightError

from tailrd.errors import RenderError
from tailrd.render.pdf import sanitize_pdf


class ChromiumRenderer:
    def __init__(self) -> None:
        self._pw: Playwright | None = None
        self._browser: Browser | None = None

    def __enter__(self) -> ChromiumRenderer:
        try:
            self._pw = sync_playwright().start()
            self._browser = self._pw.chromium.launch()
        except (PlaywrightError, OSError) as exc:
            self.close()
            raise RenderError(
                "The PDF engine could not be started. Run 'tailrd doctor' and follow its advice.",
                detail=str(exc)[:300],
            ) from exc
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.close()

    def close(self) -> None:
        if self._browser is not None:
            self._browser.close()
        if self._pw is not None:
            self._pw.stop()
        self._browser = self._pw = None

    def render(self, html: str) -> bytes:
        if self._browser is None:
            raise RenderError("The PDF engine is not running.")
        page = self._browser.new_page()
        try:
            page.set_content(html, wait_until="load")
            raw = page.pdf(
                prefer_css_page_size=True, print_background=True, tagged=False, outline=False
            )
            return sanitize_pdf(raw)
        except PlaywrightError as exc:
            raise RenderError("The PDF could not be created.", detail=str(exc)[:300]) from exc
        finally:
            page.close()
