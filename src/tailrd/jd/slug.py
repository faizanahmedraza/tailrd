"""Job IDs: use the one in the posting, or make a short stable slug."""

from __future__ import annotations

import hashlib
import re

from tailrd.output.naming import sanitize_component

_ID_LABEL = re.compile(
    r"(?:kennziffer|referenznummer|referenz|reference(?:\s+number)?|ref\.?|job[\s-]?id|"
    r"req(?:uisition)?[\s-]?(?:id|no\.?|number)|stellen-?id|stellennummer)"
    r"\s*[:#]?\s*([A-Za-z0-9][A-Za-z0-9\-_/.]{2,29})",
    re.IGNORECASE,
)


def find_job_id(text: str) -> str | None:
    """A labelled reference number from the posting text, if there is one."""
    match = _ID_LABEL.search(text)
    if not match:
        return None
    return match.group(1).rstrip(".-_/")


def make_job_id(explicit: str | None, company: str, title: str) -> tuple[str, bool]:
    """Return (job_id, was_generated). The same company and title always give the same slug."""
    if explicit and (cleaned := sanitize_component(explicit, max_len=30, fallback="")):
        return cleaned, False
    digest = hashlib.sha1(
        f"{company.casefold()}|{title.casefold()}".encode(), usedforsecurity=False
    )
    return f"ref-{digest.hexdigest()[:6]}", True
