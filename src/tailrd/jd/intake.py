"""Get job text from pasted text or a link."""

from __future__ import annotations

from tailrd.errors import JdIncompleteError
from tailrd.jd.fetcher import fetch_page


def get_job_text(text: str | None, url: str | None, *, proxy: str = "") -> tuple[str, str | None]:
    """Return (job_text, source_url). Pasted text wins; otherwise the link is fetched safely."""
    clean_url = url.strip() if url and url.strip() else None
    if text and text.strip():
        return text, clean_url
    if clean_url:
        page = fetch_page(clean_url, proxy=proxy)
        return page.text, page.final_url
    raise JdIncompleteError("Paste the job description or give a link to it.")
