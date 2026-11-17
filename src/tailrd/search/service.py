"""Orchestrates gated job search: remote AI web search + keyless boards + plain-code verification."""

from __future__ import annotations

from datetime import UTC, date, datetime

import httpx

from tailrd.ai_status import job_search_status
from tailrd.config import Settings
from tailrd.errors import ConfigError, PlanLimitError, TailrdError
from tailrd.jd.fetcher import build_page_client, download_page, system_resolver
from tailrd.llm.base import WebSearchClient
from tailrd.llm.factory import create_client
from tailrd.search.boards import fetch_board_candidates
from tailrd.search.finder import find_candidates, find_company_site_candidates
from tailrd.search.models import JobCandidate, SearchPreferences, SearchRun
from tailrd.search.verify import Downloader, verify_candidates
from tailrd.tracker.repo import TrackerRepo


def ensure_job_search_ready(settings: Settings) -> None:
    """Raise ConfigError unless a remote AI model is ready and job search is enabled."""
    status = job_search_status(settings)
    if not status.active:
        raise ConfigError(status.reason)


def run_job_search(
    prefs: SearchPreferences,
    settings: Settings,
    *,
    client: WebSearchClient | None = None,
    downloader: Downloader | None = None,
    board_http: httpx.Client | None = None,
    tracker_repo: TrackerRepo | None = None,
    now: datetime | None = None,
) -> SearchRun:
    """Run live web search + optional keyless job board feeds and verify every result."""
    if client is None:
        ensure_job_search_ready(settings)
        raw_client = create_client(settings)
        if not isinstance(raw_client, WebSearchClient):
            raise ConfigError(
                f"Provider '{settings.llm_provider}' does not support live web search."
            )
        search_client: WebSearchClient = raw_client
    else:
        search_client = client

    moment = now or datetime.now(UTC)
    today = moment.date() if isinstance(moment, datetime) else date.today()

    candidates: list[JobCandidate] = []
    warnings: list[str] = []
    checked_sources: list[str] = [f"{search_client.provider} web search"]

    ai_candidates, grounding_urls = find_candidates(prefs, search_client, today=today)
    candidates.extend(ai_candidates)

    if prefs.include_company_sites:
        try:
            site_candidates, site_urls = find_company_site_candidates(
                prefs, search_client, today=today
            )
        except PlanLimitError:
            raise
        except TailrdError as exc:
            warnings.append(f"Company career site search could not finish: {exc.user_message}")
        else:
            candidates.extend(site_candidates)
            grounding_urls |= site_urls
            checked_sources.append("company career sites")

    if prefs.include_job_boards:
        board_rows, board_warnings, board_names = fetch_board_candidates(
            prefs, client=board_http, proxy=settings.http_proxy, today=today
        )
        candidates.extend(board_rows)
        warnings.extend(board_warnings)
        checked_sources.extend(board_names)

    if downloader is None:
        page_http = build_page_client(proxy=settings.http_proxy, timeout=8.0)
        try:
            verified, unverified, dropped = verify_candidates(
                candidates,
                prefs,
                lambda url: download_page(
                    url, client=page_http, resolver=system_resolver, proxy=settings.http_proxy
                ),
                grounding_urls=grounding_urls,
                tracker_repo=tracker_repo,
                today=today,
            )
        finally:
            page_http.close()
    else:
        verified, unverified, dropped = verify_candidates(
            candidates,
            prefs,
            downloader,
            grounding_urls=grounding_urls,
            tracker_repo=tracker_repo,
            today=today,
        )

    if not candidates:
        warnings.append("No matching job candidates were found for these preferences.")

    return SearchRun(
        preference_name=prefs.name,
        ran_at=moment,
        results=verified,
        unverified=unverified,
        dropped=dropped,
        warnings=warnings,
        sources_checked=checked_sources,
    )
