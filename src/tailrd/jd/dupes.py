"""Duplicate job check: same text, or same company and title, as an earlier application."""

from __future__ import annotations

import hashlib
import re

from tailrd.models.application import Application
from tailrd.models.jd import JobDescription
from tailrd.tracker.repo import TrackerRepo


def jd_hash(text: str) -> str:
    """Stable hash of the job text, ignoring case, spacing and punctuation."""
    normalised = re.sub(r"\W+", " ", text.casefold()).strip()
    return hashlib.sha256(normalised.encode("utf-8")).hexdigest()[:16]


def find_duplicate(repo: TrackerRepo, jd: JobDescription) -> Application | None:
    """The most recent earlier application for this job, if any."""
    same_text = repo.find_by_hash(jd_hash(jd.raw_text))
    if same_text:
        return same_text[0]
    same_job = repo.find_by_company_role(jd.company, jd.role_title)
    return same_job[0] if same_job else None
