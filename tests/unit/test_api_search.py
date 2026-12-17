"""Web and CLI tests for the optional remote-AI job search feature."""

from __future__ import annotations

import json
import re
import sqlite3
from collections.abc import Iterator
from datetime import date, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from tailrd.api.main import create_app
from tailrd.cli import app as cli_app
from tailrd.config import Settings
from tailrd.errors import PageStatusError, PlanLimitError
from tailrd.jd.fetcher import DownloadedPage
from tailrd.llm.base import LlmRequest, T, WebSearchReply, WebSearchSource
from tailrd.llm.fake import FakeLlmClient
from tailrd.profile.rules import parse_with_rules
from tailrd.profile.store import ProfileStore

ROOT = Path(__file__).parent.parent.parent


def _active_settings(tmp_path: Path) -> Settings:
    return Settings(  # type: ignore[call-arg]
        _env_file=None,
        TAILRD_LLM_PROVIDER="gemini",
        GEMINI_API_KEY="test-key",
        TAILRD_JOB_SEARCH_ENABLED=True,
        TAILRD_DATA_DIR=str(tmp_path),
    )


def test_nav_hides_job_search_when_local_or_disabled(tmp_path: Path) -> None:
    s_local = Settings(  # type: ignore[call-arg]
        _env_file=None,
        TAILRD_LLM_PROVIDER="ollama",
        TAILRD_JOB_SEARCH_ENABLED=True,
        TAILRD_DATA_DIR=str(tmp_path),
    )
    with TestClient(create_app(s_local)) as c:
        home = c.get("/")
        assert 'href="/search"' not in home.text
        page = c.get("/search")
        assert page.status_code == 200
        assert "Job search is inactive" in page.text

    s_off = Settings(  # type: ignore[call-arg]
        _env_file=None,
        TAILRD_LLM_PROVIDER="gemini",
        GEMINI_API_KEY="test-key",
        TAILRD_JOB_SEARCH_ENABLED=False,
        TAILRD_DATA_DIR=str(tmp_path),
    )
    with TestClient(create_app(s_off)) as c:
        assert 'href="/search"' not in c.get("/").text
        assert "turned off" in c.get("/search").text


def test_settings_toggle_enables_job_search(tmp_path: Path) -> None:
    s = Settings(  # type: ignore[call-arg]
        _env_file=None,
        TAILRD_LLM_PROVIDER="gemini",
        GEMINI_API_KEY="test-key",
        TAILRD_JOB_SEARCH_ENABLED=False,
        TAILRD_DATA_DIR=str(tmp_path),
    )
    app = create_app(s)
    env_file = tmp_path / ".env"
    app.state.env_path = env_file
    with TestClient(app, follow_redirects=True) as c:
        c.headers["x-tailrd-token"] = c.app.state.token  # type: ignore[attr-defined]
        resp = c.post(
            "/settings",
            data={"provider": "gemini", "job_search_enabled": "1"},
        )
        assert resp.status_code == 200
        assert 'href="/search"' in resp.text
    assert "TAILRD_JOB_SEARCH_ENABLED=true" in env_file.read_text(encoding="utf-8")


@pytest.fixture
def active_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    settings = _active_settings(tmp_path)
    ProfileStore(settings.profile_dir).save(
        parse_with_rules((ROOT / "tests/fixtures/cv_en.txt").read_text(encoding="utf-8"))
    )
    recent = (date.today() - timedelta(days=5)).isoformat()
    search_json = json.dumps(
        {
            "jobs": [
                {
                    "url": "https://jobs.example.com/py-berlin",
                    "title": "Python Backend Engineer",
                    "company": "Nordic Systems GmbH",
                    "location": "Berlin",
                    "posted_date": recent,
                }
            ]
        }
    )
    llm = FakeLlmClient(
        lambda _req: search_json,
        sources=(
            WebSearchSource(url="https://jobs.example.com/py-berlin", title="Python Backend"),
        ),
    )
    html = f"""<!doctype html><html><head>
    <script type="application/ld+json">{{
      "@context": "https://schema.org",
      "@type": "JobPosting",
      "title": "Python Backend Engineer",
      "hiringOrganization": {{"@type": "Organization", "name": "Nordic Systems GmbH"}},
      "jobLocation": {{"@type": "Place", "address": {{"addressLocality": "Berlin"}}}},
      "datePosted": "{recent}",
      "employmentType": "FULL_TIME",
      "description": "Build FastAPI services with Python and PostgreSQL."
    }}</script></head><body><h1>Python Backend Engineer</h1></body></html>"""

    monkeypatch.setattr(
        "tailrd.search.service.download_page",
        lambda url, **_kw: DownloadedPage(html, url, "text/html"),
    )

    with TestClient(create_app(settings, llm=llm), follow_redirects=True) as c:
        c.headers["x-tailrd-token"] = c.app.state.token  # type: ignore[attr-defined]
        yield c


def test_search_run_verifies_and_opens_review_and_questions(
    active_client: TestClient, tmp_path: Path
) -> None:
    home = active_client.get("/")
    assert 'href="/search"' in home.text

    res = active_client.post(
        "/search/run",
        data={
            "action": "search",
            "name": "Berlin Backend",
            "roles": "Python Backend Engineer",
            "keywords": "FastAPI, PostgreSQL",
            "locations": "Berlin",
            "remote": "hybrid",
            "posted_within_days": "30",
            "max_results": "10",
        },
    )
    assert res.status_code == 200
    assert 'id="search-results"' in res.text
    assert "Nordic Systems GmbH" in res.text
    assert "Python Backend Engineer" in res.text
    assert "Verified" in res.text
    assert '<th scope="col">Check</th>' not in res.text
    assert "data-new-tab" in res.text
    assert "aria-label=\"Delete preference set 'Berlin Backend'\"" in res.text
    assert "Review &amp; questions" in res.text or "Review & questions" in res.text

    # Only preferences are stored on disk, never job listings.
    saved = json.loads((tmp_path / "job_search.json").read_text(encoding="utf-8"))
    assert saved["active_name"] == "Berlin Backend"
    assert "Nordic Systems" not in json.dumps(saved)

    # Clicking "Review & questions" posts to /jobs/analyze and leads straight to Step 2.
    review = active_client.post(
        "/jobs/analyze",
        data={
            "url": "https://jobs.example.com/py-berlin",
            "text": "Python Backend Engineer at Nordic Systems GmbH\nBuild FastAPI services with Python and PostgreSQL.",
        },
    )
    assert review.status_code == 200
    assert re.search(
        r'class="step-item active" aria-current="step">.*?Review &amp; questions', review.text, re.S
    )
    assert "Nordic Systems GmbH" in review.text


def test_search_plan_limit_error_shows_clear_notice(tmp_path: Path) -> None:
    class _PaidFailLlm:
        provider = "openai"
        is_local = False

        def complete_text(self, req: LlmRequest) -> str:
            return ""

        def complete_json(self, req: LlmRequest, schema: type[T]) -> T:
            raise AssertionError("not used")

        def search_web(self, req: LlmRequest, schema: type[T]) -> WebSearchReply[T]:
            raise PlanLimitError(
                "Your OpenAI plan does not cover web search: it asks for credits or pay-per-use billing."
            )

    settings = _active_settings(tmp_path)
    with TestClient(create_app(settings, llm=_PaidFailLlm()), follow_redirects=True) as c:
        c.headers["x-tailrd-token"] = c.app.state.token  # type: ignore[attr-defined]
        res = c.post(
            "/search/run",
            data={
                "action": "search",
                "name": "Default",
                "roles": "Python Engineer",
                "max_results": "10",
            },
        )
        assert res.status_code == 402
        assert "credits or pay-per-use billing" in res.text
        assert 'href="/settings"' in res.text


def test_cli_search_requires_remote_and_enabled(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TAILRD_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("TAILRD_LLM_PROVIDER", "ollama")
    monkeypatch.setenv("TAILRD_JOB_SEARCH_ENABLED", "true")
    runner = CliRunner()
    r = runner.invoke(cli_app, ["search", "run", "--role", "Python"])
    assert r.exit_code == 1
    assert "remote AI provider" in r.output


def test_search_pagination_over_20_results(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    settings = _active_settings(tmp_path)
    jobs_payload = [
        {
            "url": f"https://jobs.example.com/job-{i}",
            "title": f"Python Engineer {i}",
            "company": f"Company {i}",
            "location": "Remote, Germany",
            "remote": "remote",
        }
        for i in range(1, 26)
    ]
    llm = FakeLlmClient(lambda _req: json.dumps({"jobs": jobs_payload}))
    monkeypatch.setattr(
        "tailrd.search.service.download_page",
        lambda url, **_kw: DownloadedPage(
            f"<html><body><h1>Python Engineer {url.rsplit('-', 1)[-1]}</h1>"
            f"<p>Company {url.rsplit('-', 1)[-1]} is hiring.</p></body></html>",
            url,
            "text/html",
        ),
    )
    with TestClient(create_app(settings, llm=llm), follow_redirects=True) as c:
        c.headers["x-tailrd-token"] = c.app.state.token  # type: ignore[attr-defined]
        r1 = c.post(
            "/search/run",
            data={
                "action": "search",
                "name": "Paged",
                "roles": "Python Engineer",
                "locations": "Germany",
                "remote_locations": "EU, USA",
                "max_results": "30",
            },
        )
        assert r1.status_code == 200
        assert "Results (25)" in r1.text
        assert "page 1 of 2" in r1.text
        assert 'href="/search?page=2"' in r1.text
        assert '<span class="work-mode">Remote</span>' in r1.text
        assert "Remote, Germany" not in r1.text

        r2 = c.get("/search?page=2")
        assert r2.status_code == 200
        assert "page 2 of 2" in r2.text
        assert 'href="/search?page=1"' in r2.text


def test_search_cache_replaces_previous_in_sqlite_and_clears(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def row_count() -> int:
        with sqlite3.connect(tmp_path / "tailrd.db") as conn:
            row = conn.execute("SELECT COUNT(*) FROM search_cache").fetchone()
            return int(row[0]) if row else 0

    settings = _active_settings(tmp_path)
    llm = FakeLlmClient(
        lambda _req: json.dumps(
            {
                "jobs": [
                    {
                        "url": "https://jobs.example.com/ok",
                        "title": "Python Backend Engineer",
                        "company": "Nordic Systems GmbH",
                    },
                    {
                        "url": "https://jobs.example.com/gone",
                        "title": "Missing Role",
                        "company": "Gone Co",
                    },
                ]
            }
        ),
        sources=(WebSearchSource(url="https://jobs.example.com/ok"),),
    )

    def fake_dl(url: str, **_kw: object) -> DownloadedPage:
        if url.endswith("/gone"):
            raise PageStatusError("Not found", 404)
        return DownloadedPage(
            "<html><body><h1>Python Backend Engineer</h1><p>Nordic Systems GmbH</p></body></html>",
            url,
            "text/html",
        )

    monkeypatch.setattr("tailrd.search.service.download_page", fake_dl)

    with TestClient(create_app(settings, llm=llm), follow_redirects=True) as c1:
        c1.headers["x-tailrd-token"] = c1.app.state.token  # type: ignore[attr-defined]
        r1 = c1.post(
            "/search/run",
            data={"action": "search", "name": "Run 1", "roles": "Python Backend Engineer"},
        )
        assert r1.status_code == 200
        assert "Filtered out or failed checks (1)" in r1.text
        assert "Gone Co" in r1.text
        assert row_count() == 1

    # Fresh app instance (simulating server restart) restores both results and dropped from SQLite.
    with TestClient(create_app(settings, llm=llm), follow_redirects=True) as c2:
        c2.headers["x-tailrd-token"] = c2.app.state.token  # type: ignore[attr-defined]
        reloaded = c2.get("/search")
        assert reloaded.status_code == 200
        assert "Nordic Systems GmbH" in reloaded.text
        assert "Filtered out or failed checks (1)" in reloaded.text
        assert "Gone Co" in reloaded.text

        # Running a second search replaces the cached record (still 1 row, not 2).
        r2 = c2.post(
            "/search/run",
            data={"action": "search", "name": "Run 2", "roles": "Python Backend Engineer"},
        )
        assert r2.status_code == 200
        assert row_count() == 1

        # Clearing results removes both results and dropped checks from SQLite.
        cleared = c2.post("/search/clear")
        assert cleared.status_code == 200
        assert "Results (" not in cleared.text
        assert "Filtered out or failed checks" not in cleared.text
        assert row_count() == 0


def test_search_jobs_auto_saves_existing_and_new_preference_sets(
    active_client: TestClient, tmp_path: Path
) -> None:
    # 1. Hitting Search jobs directly (without Save preferences) saves a new set.
    r1 = active_client.post(
        "/search/run",
        data={
            "action": "search",
            "name": "Berlin",
            "roles": "Python Engineer",
            "locations": "Berlin",
        },
    )
    assert r1.status_code == 200
    saved = json.loads((tmp_path / "job_search.json").read_text(encoding="utf-8"))
    assert [p["name"] for p in saved["profiles"]] == ["Berlin"]
    assert saved["profiles"][0]["locations"] == ["Berlin"]

    # 2. Modifying fields with the same set name updates the existing set in place.
    r2 = active_client.post(
        "/search/run",
        data={
            "action": "search",
            "name": "Berlin",
            "roles": "Python Engineer",
            "locations": "Germany",
        },
    )
    assert r2.status_code == 200
    saved = json.loads((tmp_path / "job_search.json").read_text(encoding="utf-8"))
    assert [p["name"] for p in saved["profiles"]] == ["Berlin"]
    assert saved["profiles"][0]["locations"] == ["Germany"]

    # 3. Changing the set name and hitting Search jobs creates a new preference set.
    r3 = active_client.post(
        "/search/run",
        data={
            "action": "search",
            "name": "Remote EU",
            "roles": "Backend Engineer",
            "remote": "remote",
        },
    )
    assert r3.status_code == 200
    saved = json.loads((tmp_path / "job_search.json").read_text(encoding="utf-8"))
    assert [p["name"] for p in saved["profiles"]] == ["Berlin", "Remote EU"]
    assert saved["active_name"] == "Remote EU"


def test_search_hides_applied_jobs_live_and_from_cache(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tailrd.models.application import Application
    from tailrd.tracker.repo import TrackerRepo

    settings = _active_settings(tmp_path)
    repo = TrackerRepo(tmp_path / "tailrd.db")
    applied_app = repo.add(
        Application(
            company="AlreadyCo GmbH",
            role="Python Engineer",
            job_id="A1",
            jd_hash="h1",
            status="applied",
        )
    )
    later_app = repo.add(
        Application(
            company="LaterCo",
            role="Backend Engineer",
            job_id="L1",
            jd_hash="h2",
            status="draft",
        )
    )

    llm = FakeLlmClient(
        lambda _req: json.dumps(
            {
                "jobs": [
                    {
                        "url": "https://jobs.example.com/already",
                        "title": "Python Engineer (m/w/d)",
                        "company": "AlreadyCo",
                    },
                    {
                        "url": "https://jobs.example.com/later",
                        "title": "Backend Engineer",
                        "company": "LaterCo",
                    },
                    {
                        "url": "https://jobs.example.com/fresh",
                        "title": "Platform Engineer",
                        "company": "FreshCo",
                    },
                ]
            }
        ),
        sources=(
            WebSearchSource(url="https://jobs.example.com/already"),
            WebSearchSource(url="https://jobs.example.com/later"),
            WebSearchSource(url="https://jobs.example.com/fresh"),
        ),
    )

    def fake_dl(url: str, **_kw: object) -> DownloadedPage:
        pages = {
            "https://jobs.example.com/already": ("Python Engineer", "AlreadyCo"),
            "https://jobs.example.com/later": ("Backend Engineer", "LaterCo"),
            "https://jobs.example.com/fresh": ("Platform Engineer", "FreshCo"),
        }
        title, company = pages[url]
        return DownloadedPage(
            f"<html><body><h1>{title}</h1><p>{company}</p></body></html>",
            url,
            "text/html",
        )

    monkeypatch.setattr("tailrd.search.service.download_page", fake_dl)

    with TestClient(create_app(settings, llm=llm), follow_redirects=True) as client:
        client.headers["x-tailrd-token"] = client.app.state.token  # type: ignore[attr-defined]
        res = client.post(
            "/search/run",
            data={"action": "search", "name": "Test", "roles": "Engineer"},
        )
        assert res.status_code == 200
        assert "Results (2)" in res.text
        assert "LaterCo" in res.text
        assert "FreshCo" in res.text
        assert f"Already applied (#{applied_app.id})" in res.text
        # AlreadyCo must not appear in the main Results table
        results_table = res.text.split('aria-label="Verified job results"')[1].split("</table>")[0]
        assert "AlreadyCo" not in results_table

        # Now mark LaterCo as applied in the tracker and reload /search without re-running search
        assert later_app.id is not None
        repo.set_status(later_app.id, "applied", date.today())
        reloaded = client.get("/search")
        assert reloaded.status_code == 200
        assert "Results (1)" in reloaded.text
        reloaded_table = reloaded.text.split('aria-label="Verified job results"')[1].split(
            "</table>"
        )[0]
        assert "FreshCo" in reloaded_table
        assert "LaterCo" not in reloaded_table
        assert "AlreadyCo" not in reloaded_table


def test_search_web_ui_saves_company_sizes_and_direct_site_toggle(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = _active_settings(tmp_path)
    llm = FakeLlmClient(
        lambda req: json.dumps(
            {
                "jobs": [
                    {
                        "url": (
                            "https://smallco.io/careers/dev"
                            if "own career websites" in req.user
                            else "https://jobs.example.com/1"
                        ),
                        "title": "Python Engineer",
                        "company": "SmallCo" if "own career websites" in req.user else "PortalCo",
                        "company_size": "small" if "own career websites" in req.user else "large",
                        "company_type": "startup"
                        if "own career websites" in req.user
                        else "enterprise",
                    }
                ]
            }
        ),
        sources=(
            WebSearchSource(url="https://smallco.io/careers/dev"),
            WebSearchSource(url="https://jobs.example.com/1"),
        ),
    )

    def fake_dl(url: str, **_kw: object) -> DownloadedPage:
        company = "SmallCo" if "smallco" in url else "PortalCo"
        return DownloadedPage(
            f"<html><body><h1>Python Engineer</h1><p>{company}</p></body></html>",
            url,
            "text/html",
        )

    monkeypatch.setattr("tailrd.search.service.download_page", fake_dl)

    with TestClient(create_app(settings, llm=llm), follow_redirects=True) as client:
        client.headers["x-tailrd-token"] = client.app.state.token  # type: ignore[attr-defined]
        res = client.post(
            "/search/run",
            data={
                "action": "search",
                "name": "CompanyMix",
                "roles": "Python Engineer",
                "include_company_sites": "1",
                "company_sizes": ["small", "medium"],
                "company_types": ["startup", "scaleup"],
            },
        )
        assert res.status_code == 200
        assert len(llm.requests) == 2
        assert "Results (1)" in res.text
        assert "SmallCo" in res.text
        assert "Company career site" in res.text
        assert "Startup" in res.text
        assert "PortalCo" in res.text  # in Filtered out / dropped section, not Results table
        results_table = res.text.split('aria-label="Verified job results"')[1].split("</table>")[0]
        assert "PortalCo" not in results_table


def test_cli_search_save_supports_company_size_and_validation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tailrd.config import get_settings

    monkeypatch.setenv("TAILRD_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("TAILRD_LLM_PROVIDER", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setenv("TAILRD_JOB_SEARCH_ENABLED", "true")
    get_settings.cache_clear()
    try:
        runner = CliRunner()

        ok = runner.invoke(
            cli_app,
            [
                "search",
                "save",
                "--name",
                "Mix",
                "--role",
                "Python Engineer",
                "--company-size",
                "small",
                "--company-size",
                "large",
                "--company-type",
                "startup",
                "--company-type",
                "scaleup",
                "--no-company-sites",
            ],
        )
        assert ok.exit_code == 0
        saved = json.loads((tmp_path / "job_search.json").read_text(encoding="utf-8"))
        assert saved["profiles"][0]["company_sizes"] == ["small", "large"]
        assert saved["profiles"][0]["company_types"] == ["startup", "scaleup"]
        assert saved["profiles"][0]["include_company_sites"] is False

        bad = runner.invoke(
            cli_app,
            ["search", "save", "--role", "Python Engineer", "--company-size", "giant"],
        )
        assert bad.exit_code == 1
        assert "small, medium, large" in bad.output

        bad_type = runner.invoke(
            cli_app,
            ["search", "save", "--role", "Python Engineer", "--company-type", "mega"],
        )
        assert bad_type.exit_code == 1
        assert "startup" in bad_type.output
    finally:
        get_settings.cache_clear()
