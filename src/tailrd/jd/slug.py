"""Job IDs: use the one in the posting, or make a short stable slug."""

from __future__ import annotations

import hashlib
import re

from tailrd.output.naming import sanitize_component

_ID_LABEL = re.compile(
    r"\b(?:kennziffer|referenznummer|referenz|reference(?:\s+number)?|ref\.?|job[\s-]?id|"
    r"req(?:uisition)?[\s-]?(?:id|no\.?|number)|stellen-?id|stellennummer)"
    r"\s*([:#])?\s*(?!https?:|www\.)([A-Za-z0-9][A-Za-z0-9\-_/.]{2,29})",
    re.IGNORECASE,
)
# "HRB 14720" is the company's number in the German commercial register, the same for every job.
_REGISTER_NUMBER = re.compile(r"HR[AB][\s\-_/.]*\d*(?:\s*[A-Z])?", re.IGNORECASE)
_GENDER = re.compile(r"\b[mwfdx](?:\s*[/|*]\s*[mwfdx])+\b", re.IGNORECASE)


def is_register_number(value: str) -> bool:
    return _REGISTER_NUMBER.fullmatch(value.strip()) is not None


def find_job_id(text: str) -> str | None:
    """A labelled reference number from the posting text, if there is one.

    Without a colon or hash after the label the value must contain a digit, so words such as
    "reference letter" or "preferred" are not taken for an id."""
    for match in _ID_LABEL.finditer(text):
        ident = match.group(2).rstrip(".-_/")
        if is_register_number(ident):
            continue
        if len(ident) >= 3 and (match.group(1) or any(c.isdigit() for c in ident)):
            return ident
    return None


def role_key(role: str) -> str:
    """A role title for comparing: no case, brackets, (m/w/d) markers or punctuation."""
    text = re.sub(r"\([^)]*\)|\[[^\]]*\]", " ", role.casefold())
    return re.sub(r"[\W_]+", " ", _GENDER.sub(" ", text)).strip()


def make_job_id(explicit: str | None, company: str, title: str) -> tuple[str, bool]:
    """Return (job_id, was_generated). The same company and title always give the same slug."""
    if explicit and (cleaned := sanitize_component(explicit, max_len=30, fallback="")):
        return cleaned, False
    digest = hashlib.sha1(
        f"{company.casefold()}|{title.casefold()}".encode(), usedforsecurity=False
    )
    return f"ref-{digest.hexdigest()[:6]}", True
