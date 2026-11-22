"""Build web-search queries from saved preferences and parse candidate postings."""

from __future__ import annotations

import json
from datetime import date

from pydantic import BaseModel, Field

from tailrd.errors import ProfileValidationError
from tailrd.llm.base import LlmRequest, WebSearchClient
from tailrd.llm.prompt_loader import load_prompt
from tailrd.search.models import (
    COMPANY_SITE_ATTRIBUTION,
    JobCandidate,
    SearchPreferences,
    is_company_career_url,
    normalize_company_size,
    normalize_company_type,
    normalize_location_and_remote,
)


class _CandidateItem(BaseModel):
    url: str
    title: str
    company: str
    location: str | None = None
    remote: str | None = None
    employment_type: str | None = None
    posted_date: str | None = None
    company_size: str | None = None
    company_type: str | None = None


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
        "company_sizes": prefs.company_sizes,
        "company_types": prefs.company_types,
        "max_results": prefs.max_results,
    }


def find_candidates(
    prefs: SearchPreferences,
    client: WebSearchClient,
    *,
    today: date | None = None,
) -> tuple[list[JobCandidate], set[str]]:
    """Ask the remote AI model to run a web search and return raw candidates + grounding URLs."""
    return _search(prefs, client, "job_search", today=today, company_sites_only=False)


def find_company_site_candidates(
    prefs: SearchPreferences,
    client: WebSearchClient,
    *,
    today: date | None = None,
) -> tuple[list[JobCandidate], set[str]]:
    """Second web search aimed at postings on companies' own career sites (any company size).

    Results that turn out to be job portal links are left out: the general search covers those.
    """
    return _search(prefs, client, "job_search_company_sites", today=today, company_sites_only=True)


def _search(
    prefs: SearchPreferences,
    client: WebSearchClient,
    prompt_name: str,
    *,
    today: date | None,
    company_sites_only: bool,
) -> tuple[list[JobCandidate], set[str]]:
    if not (prefs.roles or prefs.keywords):
        raise ProfileValidationError("Add at least one desired role or keyword before searching.")
    prompt = load_prompt(prompt_name)
    payload = build_search_payload(prefs, today=today)
    where = (
        "on the hiring companies' own career websites" if company_sites_only else "on the live web"
    )
    user_msg = (
        f"Search {where} for open job postings matching these preferences:\n"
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
        on_company_site = is_company_career_url(url)
        if company_sites_only and not on_company_site:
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
                source_attribution=COMPANY_SITE_ATTRIBUTION if on_company_site else "",
                company_size=normalize_company_size(item.company_size),
                company_type=normalize_company_type(item.company_type),
            )
        )
    return candidates, grounding_urls
