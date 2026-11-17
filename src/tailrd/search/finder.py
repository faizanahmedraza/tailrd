"""Build web-search queries from saved preferences and parse candidate postings."""

from __future__ import annotations

import json
from datetime import date

from pydantic import BaseModel, Field

from tailrd.errors import ProfileValidationError
from tailrd.llm.base import LlmRequest, WebSearchClient
from tailrd.llm.prompt_loader import load_prompt
from tailrd.search.models import JobCandidate, SearchPreferences, normalize_location_and_remote


class _CandidateItem(BaseModel):
    url: str
    title: str
    company: str
    location: str | None = None
    remote: str | None = None
    employment_type: str | None = None
    posted_date: str | None = None


class _CandidateList(BaseModel):
    jobs: list[_CandidateItem] = Field(default_factory=list)


def _safe_date(raw: str | None) -> date | None:
    if not raw:
        return None
    text = raw.strip()
    if len(text) >= 10:
        try:
            return date.fromisoformat(text[:10])
        except ValueError:
            return None
    return None


def build_search_payload(
    prefs: SearchPreferences, *, today: date | None = None
) -> dict[str, object]:
    """Only search preferences go to the remote model. Never any profile or personal data."""
    day = today or date.today()
    return {
        "today": day.isoformat(),
        "roles": prefs.roles,
        "keywords": prefs.keywords,
        "exclude_keywords": prefs.exclude_keywords,
        "locations": prefs.locations,
        "remote_locations": prefs.remote_locations,
        "remote": prefs.remote,
        "employment_types": prefs.employment_types,
        "seniority": prefs.seniority,
        "languages": prefs.languages,
        "posted_within_days": prefs.posted_within_days,
        "exclude_companies": prefs.exclude_companies,
        "include_sites": prefs.include_sites,
        "exclude_sites": prefs.exclude_sites,
        "max_results": prefs.max_results,
    }


def find_candidates(
    prefs: SearchPreferences,
    client: WebSearchClient,
    *,
    today: date | None = None,
) -> tuple[list[JobCandidate], set[str]]:
    """Ask the remote AI model to run a web search and return raw candidates + grounding URLs."""
    if not (prefs.roles or prefs.keywords):
        raise ProfileValidationError("Add at least one desired role or keyword before searching.")
    prompt = load_prompt("job_search")
    payload = build_search_payload(prefs, today=today)
    user_msg = (
        "Search the live web for open job postings matching these preferences:\n"
        f"<search_preferences>\n{json.dumps(payload, ensure_ascii=False, indent=2)}\n</search_preferences>"
    )
    reply = client.search_web(
        LlmRequest(prompt.text, user_msg, task="write", temperature=0.1),
        _CandidateList,
    )
    grounding_urls = {s.url.strip() for s in reply.sources if s.url.strip()}
    candidates: list[JobCandidate] = []
    for item in reply.data.jobs:
        url = item.url.strip()
        title = item.title.strip()
        company = item.company.strip()
        if not (url and title and company):
            continue
        location, remote = normalize_location_and_remote(item.location, item.remote)
        candidates.append(
            JobCandidate(
                url=url,
                title=title,
                company=company,
                location=location,
                remote=remote,
                employment_type=item.employment_type.strip() if item.employment_type else None,
                posted_date=_safe_date(item.posted_date),
                source="web_search",
            )
        )
    return candidates, grounding_urls
