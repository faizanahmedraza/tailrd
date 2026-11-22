"""Unit tests for job search gating, preference persistence, and query building."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest

from tailrd.ai_status import job_search_status
from tailrd.config import Settings
from tailrd.errors import ConfigError, ProfileValidationError
from tailrd.llm.base import WebSearchSource
from tailrd.llm.fake import FakeLlmClient
from tailrd.search.finder import build_search_payload, find_candidates, find_company_site_candidates
from tailrd.search.models import (
    SearchPreferences,
    is_company_career_url,
    normalize_company_size,
)
from tailrd.search.service import ensure_job_search_ready
from tailrd.search.store import SearchPreferencesStore


def make_settings(**env: str | bool) -> Settings:
    return Settings(_env_file=None, **env)  # type: ignore[call-arg]


def test_job_search_gating_requires_ready_remote_ai_and_toggle() -> None:
    # Local providers stay inactive even when enabled.
    s_ollama = make_settings(TAILRD_LLM_PROVIDER="ollama", TAILRD_JOB_SEARCH_ENABLED=True)
    assert not job_search_status(s_ollama).active

    s_fake = make_settings(TAILRD_LLM_PROVIDER="fake", TAILRD_JOB_SEARCH_ENABLED=True)
    assert not job_search_status(s_fake).active

    # Remote provider without an API key stays inactive.
    s_no_key = make_settings(TAILRD_LLM_PROVIDER="gemini", TAILRD_JOB_SEARCH_ENABLED=True)
    st_no_key = job_search_status(s_no_key)
    assert not st_no_key.active
    assert "API key" in st_no_key.reason

    # Remote provider with key, but toggle off -> inactive.
    s_off = make_settings(
        TAILRD_LLM_PROVIDER="gemini", GEMINI_API_KEY="test-key", TAILRD_JOB_SEARCH_ENABLED=False
    )
    assert not job_search_status(s_off).active
    with pytest.raises(ConfigError, match="Settings"):
        ensure_job_search_ready(s_off)

    # Remote provider with key AND toggle on -> active.
    s_on = make_settings(
        TAILRD_LLM_PROVIDER="gemini", GEMINI_API_KEY="test-key", TAILRD_JOB_SEARCH_ENABLED=True
    )
    assert job_search_status(s_on).active
    ensure_job_search_ready(s_on)


def test_preferences_store_crud(tmp_path: Path) -> None:
    store = SearchPreferencesStore(tmp_path / "job_search.json")
    assert store.get() is None

    p1 = SearchPreferences(
        name="Berlin Backend",
        roles=["Backend Engineer"],
        keywords=["Python", "FastAPI"],
        locations=["Berlin"],
        remote="hybrid",
        employment_types=["full-time"],
    )
    p2 = SearchPreferences(
        name="Remote Data",
        roles=["Data Engineer"],
        remote="remote",
        posted_within_days=14,
    )
    store.save(p1)
    data = store.save(p2)
    assert data.active_name == "Remote Data"
    assert [p.name for p in data.profiles] == ["Berlin Backend", "Remote Data"]

    store.set_active("Berlin Backend")
    active = store.get()
    assert active is not None and active.name == "Berlin Backend"

    store.delete("Berlin Backend")
    remaining = store.load_all()
    assert [p.name for p in remaining.profiles] == ["Remote Data"]
    assert remaining.active_name == "Remote Data"


def test_finder_sends_only_preferences_and_parses_candidates() -> None:
    prefs = SearchPreferences(
        name="Backend",
        roles=["Python Engineer"],
        keywords=["FastAPI"],
        locations=["Berlin"],
        exclude_companies=["BadCo"],
    )
    payload = build_search_payload(prefs, today=date(2026, 11, 17))
    assert payload["roles"] == ["Python Engineer"]
    assert "full_name" not in payload
    assert "experience" not in payload

    reply_json = json.dumps(
        {
            "jobs": [
                {
                    "url": "https://jobs.example.com/1",
                    "title": "Python Engineer",
                    "company": "Acme GmbH",
                    "location": "Berlin",
                    "remote": "hybrid",
                    "employment_type": "full-time",
                    "posted_date": "2026-11-10",
                },
                {
                    "url": "https://jobs.example.com/2",
                    "title": "Backend Dev",
                    "company": "Beta AG",
                    "posted_date": "invalid-date",
                },
            ]
        }
    )
    fake = FakeLlmClient(
        lambda _req: reply_json,
        sources=(WebSearchSource(url="https://jobs.example.com/1", title="Python Engineer"),),
    )
    cands, sources = find_candidates(prefs, fake, today=date(2026, 11, 17))
    assert len(cands) == 2
    assert cands[0].posted_date == date(2026, 11, 10)
    assert cands[1].posted_date is None
    assert "https://jobs.example.com/1" in sources
    assert "<search_preferences>" in fake.requests[0].user


def test_finder_requires_role_or_keyword() -> None:
    fake = FakeLlmClient()
    with pytest.raises(ProfileValidationError, match="role or keyword"):
        find_candidates(SearchPreferences(name="Empty"), fake)


def test_company_career_url_and_size_helpers() -> None:
    assert is_company_career_url("https://acme.de/karriere/python-engineer") is True
    assert is_company_career_url("https://careers.smallstartup.io/role-1") is True
    assert is_company_career_url("https://boards.greenhouse.io/acme/jobs/123") is True
    assert is_company_career_url("https://acme.jobs.personio.de/job/456") is True
    assert is_company_career_url("https://acme.myworkdayjobs.com/en-US/Careers/job/789") is True

    assert is_company_career_url("https://www.linkedin.com/jobs/view/123") is False
    assert is_company_career_url("https://de.indeed.com/viewjob?jk=abc") is False
    assert is_company_career_url("https://www.stepstone.de/stellenangebote--123.html") is False
    assert is_company_career_url("https://www.arbeitnow.com/jobs/123") is False

    assert normalize_company_size("startup") == "small"
    assert normalize_company_size("Mittelstand SME") == "medium"
    assert normalize_company_size("Enterprise corporation") == "large"
    assert normalize_company_size("unknown") is None


def test_normalize_company_type_and_payload() -> None:
    from tailrd.search.models import normalize_company_type

    assert normalize_company_type("Early-stage Startup") == "startup"
    assert normalize_company_type("Growth-stage scale-up") == "scaleup"
    assert normalize_company_type("German Mittelstand") == "sme"
    assert normalize_company_type("Global Corporation") == "enterprise"
    assert normalize_company_type("Digital Agency / Consulting") == "agency"
    assert normalize_company_type("Research institute") == "public-research"
    assert normalize_company_type("unknown") is None

    prefs = SearchPreferences(
        name="Startups",
        roles=["Python Engineer"],
        company_types=["startup", "scaleup"],
    )
    reply_json = json.dumps(
        {
            "jobs": [
                {
                    "url": "https://seedco.io/careers/python-dev",
                    "title": "Python Engineer",
                    "company": "SeedCo",
                    "company_type": "Early-stage startup",
                }
            ]
        }
    )
    fake = FakeLlmClient(
        lambda _req: reply_json,
        sources=(WebSearchSource(url="https://seedco.io/careers/python-dev"),),
    )
    cands, _ = find_company_site_candidates(prefs, fake, today=date(2026, 11, 22))
    assert [c.company_type for c in cands] == ["startup"]
    assert "company_types" in fake.requests[0].user


def test_find_company_site_candidates_filters_portals_and_sets_attribution() -> None:
    prefs = SearchPreferences(
        name="Direct",
        roles=["Python Engineer"],
        company_sizes=["small", "medium"],
    )
    reply_json = json.dumps(
        {
            "jobs": [
                {
                    "url": "https://www.linkedin.com/jobs/view/999",
                    "title": "Python Engineer",
                    "company": "PortalCopy",
                    "company_size": "large",
                },
                {
                    "url": "https://smallstartup.io/careers/python-dev",
                    "title": "Python Engineer",
                    "company": "SmallStartup",
                    "company_size": "startup",
                },
                {
                    "url": "https://boards.greenhouse.io/midco/jobs/42",
                    "title": "Backend Engineer",
                    "company": "MidCo",
                    "company_size": "medium",
                },
            ]
        }
    )
    fake = FakeLlmClient(
        lambda _req: reply_json,
        sources=(WebSearchSource(url="https://smallstartup.io/careers/python-dev"),),
    )
    cands, _ = find_company_site_candidates(prefs, fake, today=date(2026, 11, 17))
    assert [c.company for c in cands] == ["SmallStartup", "MidCo"]
    assert all(c.source_attribution == "Company career site" for c in cands)
    assert [c.company_size for c in cands] == ["small", "medium"]
    assert "company_sizes" in fake.requests[0].user
