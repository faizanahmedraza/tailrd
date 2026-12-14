"""Get job text from pasted text or a link."""

from __future__ import annotations

import re

from tailrd.errors import JdIncompleteError
from tailrd.jd.fetcher import fetch_page

_LONE_LINK = re.compile(r"https?://\S+", re.IGNORECASE)


def get_job_text(text: str | None, url: str | None, *, proxy: str = "") -> tuple[str, str | None]:
    """Return (job_text, source_url). Pasted text wins; otherwise the link is fetched safely.

    Text that is nothing but a link counts as the link.
    """
    pasted = text.strip() if text else ""
    clean_url = url.strip() if url and url.strip() else None
    if not clean_url and _LONE_LINK.fullmatch(pasted):
        clean_url, pasted = pasted, ""
    if text and pasted:
        return text, clean_url
    if clean_url:
        page = fetch_page(clean_url, proxy=proxy)
        return page.text, page.final_url
    raise JdIncompleteError("Paste the job description or give a link to it.")
