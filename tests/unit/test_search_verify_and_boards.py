"""Unit tests for plain-code job verification and keyless public job board feeds."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime
from pathlib import Path

import httpx

from tailrd.errors import BadLinkError, JdFetchError, PageStatusError
from tailrd.jd.fetcher import DownloadedPage
from tailrd.models.application import Application
from tailrd.search.boards import (
    ARBEITNOW_URL,
    ARBEITSAGENTUR_URL,
    HIMALAYAS_URL,
    REMOTIVE_URL,
    fetch_board_candidates,
)
from tailrd.search.models import JobCandidate, SearchPreferences, normalize_location_and_remote
from tailrd.search.verify import canonical_url, verify_candidates
from tailrd.tracker.repo import TrackerRepo


def _jsonld_html(
    *,
    title: str,
    company: str,
    location: str = "Berlin",
    date_posted: str = "2026-11-12",
    valid_through: str | None = None,
    description: str = "Build reliable Python backend services and APIs with our engineering team.",
) -> str:
    payload: dict[str, object] = {
        "@context": "https://schema.org",
        "@type": "JobPosting",
        "title": title,
        "hiringOrganization": {"@type": "Organization", "name": company},
        "jobLocation": {"@type": "Place", "address": {"addressLocality": location}},
        "datePosted": date_posted,
        "employmentType": "FULL_TIME",
        "description": f"<p>{description}</p>",
    }
    if valid_through:
        payload["validThrough"] = valid_through
    return f"""<!doctype html><html><head>
<script type="application/ld+json">{json.dumps(payload)}</script>
</head><body><h1>{title}</h1><p>{company}</p><p>{description}</p></body></html>"""


def test_canonical_url_strips_tracking_and_trailing_slash() -> None:
    a = canonical_url("HTTPS://Jobs.Example.com/role/123/?utm_source=x&gh_src=y#top")
    b = canonical_url("https://jobs.example.com/role/123")
    assert a == b == "https://jobs.example.com/role/123"


def test_verify_candidates_checks_jsonld_text_closed_expired_and_blocks(tmp_path: Path) -> None:
    repo = TrackerRepo(tmp_path / "tailrd.db")
    tracked = repo.add(
        Application(company="Acme GmbH", role="Python Engineer", job_id="J1", jd_hash="h")
    )

    pages: dict[str, DownloadedPage | Exception] = {
        "https://jobs.example.com/jsonld?utm_source=foo": DownloadedPage(
            body=_jsonld_html(
                title="Python Engineer", company="Acme GmbH", date_posted="2026-11-14"
            ),
            final_url="https://jobs.example.com/jsonld",
            content_type="text/html",
        ),
        "https://jobs.example.com/expired": DownloadedPage(
            body=_jsonld_html(
                title="Old Role",
                company="OldCo",
                date_posted="2026-10-01",
                valid_through="2026-11-01",
            ),
            final_url="https://jobs.example.com/expired",
            content_type="text/html",
        ),
        "https://jobs.example.com/closed": DownloadedPage(
            body="<html><body><h1>Backend Dev</h1><p>Beta AG</p><p>This job is no longer available.</p></body></html>",
            final_url="https://jobs.example.com/closed",
            content_type="text/html",
        ),
        "https://jobs.example.com/text-ok": DownloadedPage(
            body="<html><body><h1>Data Platform Engineer</h1><p>Gamma Tech is hiring a Data Platform Engineer in Munich.</p></body></html>",
            final_url="https://jobs.example.com/text-ok",
            content_type="text/html",
        ),
        "https://jobs.example.com/mismatch": DownloadedPage(
            body="<html><body><h1>Welcome to our blog</h1><p>Read news and updates here.</p></body></html>",
            final_url="https://jobs.example.com/mismatch",
            content_type="text/html",
        ),
        "https://jobs.example.com/gone": PageStatusError("Not found", 404),
        "https://www.linkedin.com/jobs/view/123": PageStatusError("Blocked", 403),
        "https://hallucinated.example.com/999": PageStatusError("Blocked", 403),
        "http://127.0.0.1/secret": BadLinkError("Local blocked"),
        "https://js-only.example.com/job": JdFetchError("Too short"),
    }

    candidates = [
        JobCandidate(
            url="https://jobs.example.com/jsonld?utm_source=foo",
            title="Wrong Title",
            company="Wrong Co",
        ),
        JobCandidate(url="https://jobs.example.com/expired", title="Old Role", company="OldCo"),
        JobCandidate(url="https://jobs.example.com/closed", title="Backend Dev", company="Beta AG"),
        JobCandidate(
            url="https://jobs.example.com/text-ok",
            title="Data Platform Engineer",
            company="Gamma Tech",
        ),
        JobCandidate(
            url="https://jobs.example.com/mismatch", title="Staff Engineer", company="Delta Corp"
        ),
        JobCandidate(url="https://jobs.example.com/gone", title="Missing Job", company="Gone Co"),
        JobCandidate(
            url="https://www.linkedin.com/jobs/view/123", title="Python Dev", company="LinkedCo"
        ),
        JobCandidate(
            url="https://hallucinated.example.com/999", title="Fake Job", company="FakeCo"
        ),
        JobCandidate(url="http://127.0.0.1/secret", title="Local", company="LocalCo"),
        JobCandidate(
            url="https://js-only.example.com/job",
            title="JS Role",
            company="ArbeitnowCo",
            source="arbeitnow",
        ),
    ]

    def fake_download(url: str) -> DownloadedPage:
        item = pages[url]
        if isinstance(item, Exception):
            raise item
        return item

    prefs = SearchPreferences(name="Test", roles=["Engineer"], posted_within_days=30)
    verified, unverified, dropped = verify_candidates(
        candidates,
        prefs,
        fake_download,
        grounding_urls={"https://www.linkedin.com/jobs/view/123"},
        tracker_repo=repo,
        today=date(2026, 11, 17),
    )

    assert [v.verification for v in verified] == ["verified", "checked"]
    assert verified[0].company == "Acme GmbH"
    assert verified[0].role_title == "Python Engineer"
    assert verified[0].posted_date == date(2026, 11, 14)
    assert verified[0].already_tracked_id == tracked.id
    assert verified[1].company == "Gamma Tech"

    # Grounded blocked URL and board-API JS-only URL become unverified; ungrounded 403 is dropped!
    assert {u.company for u in unverified} == {"LinkedCo", "ArbeitnowCo"}
    reasons = {d.company: d.reason for d in dropped}
    assert "expired" in reasons["OldCo"].lower()
    assert "closed" in reasons["Beta AG"].lower()
    assert "match" in reasons["Delta Corp"].lower()
    assert "404" in reasons["Gone Co"]
    assert "not grounded" in reasons["FakeCo"].lower()
    assert "unreachable" in reasons["LocalCo"].lower()


def test_boards_fetch_and_resilience() -> None:
    ts_recent = int(datetime(2026, 11, 15, 10, 0, tzinfo=UTC).timestamp())
    ts_old = int(datetime(2026, 1, 1, 10, 0, tzinfo=UTC).timestamp())

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url.startswith(ARBEITNOW_URL):
            if "page=2" in url:
                return httpx.Response(200, json={"data": []})
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "slug": "python-berlin",
                            "company_name": "Klara Tech",
                            "title": "Python Backend Developer",
                            "description": "<p>Build FastAPI services in Berlin.</p>",
                            "remote": False,
                            "url": "https://www.arbeitnow.com/jobs/klara-python",
                            "tags": ["Python"],
                            "job_types": ["Full Time"],
                            "location": "Berlin",
                            "created_at": ts_recent,
                        },
                        {
                            "slug": "old-role",
                            "company_name": "Ancient GmbH",
                            "title": "Python Developer",
                            "description": "<p>Old.</p>",
                            "remote": False,
                            "url": "https://www.arbeitnow.com/jobs/old",
                            "tags": ["Python"],
                            "job_types": ["Full Time"],
                            "location": "Berlin",
                            "created_at": ts_old,
                        },
                    ]
                },
            )
        if url.startswith(REMOTIVE_URL):
            return httpx.Response(
                200,
                json={
                    "jobs": [
                        {
                            "url": "https://remotive.com/remote-jobs/software-dev/py-1",
                            "title": "Senior Python Developer",
                            "company_name": "RemoteWorks",
                            "candidate_required_location": "Berlin, Germany",
                            "job_type": "full_time",
                            "publication_date": "2026-11-16T00:00:00",
                            "description": "<p>Remote Python engineering.</p>",
                        }
                    ]
                },
            )
        if url.startswith(HIMALAYAS_URL):
            return httpx.Response(
                200,
                json={
                    "jobs": [
                        {
                            "title": "Python Platform Engineer",
                            "companyName": "CloudPeak",
                            "description": "<p>Remote Python engineering in Berlin.</p>",
                            "employmentType": "Full Time",
                            "locationRestrictions": [{"alpha2": "DE", "name": "Berlin, Germany"}],
                            "pubDate": "2026-11-16T12:00:00Z",
                            "applicationLink": "https://himalayas.app/companies/cloudpeak/jobs/py",
                        }
                    ]
                },
            )
        if url.startswith(ARBEITSAGENTUR_URL):
            return httpx.Response(503, text="Service unavailable")
        return httpx.Response(404)

    prefs = SearchPreferences(
        name="Berlin Python",
        roles=["Python Developer", "Python Platform Engineer"],
        locations=["Berlin"],
        posted_within_days=30,
    )
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        cands, warnings, checked = fetch_board_candidates(
            prefs, client=client, today=date(2026, 11, 17)
        )

    assert len(cands) == 3
    assert {c.source for c in cands} == {"arbeitnow", "remotive", "himalayas"}
    rem = next(c for c in cands if c.source == "remotive")
    assert rem.source_attribution == "Remotive"
    assert any("Bundesagentur" in w for w in warnings)
    assert "Arbeitnow" in checked and "Remotive" in checked and "Himalayas" in checked


def test_location_formatting_and_regional_remote_locations() -> None:
    assert normalize_location_and_remote("Remote, Germany", None) == ("Germany", "remote")
    assert normalize_location_and_remote("Remote Germany", None) == ("Germany", "remote")
    assert normalize_location_and_remote("Berlin, Germany", "hybrid") == (
        "Berlin, Germany",
        "hybrid",
    )
    assert normalize_location_and_remote("Remote", None) == (None, "remote")
    many_codes = ", ".join(
        [
            "BR",
            "CO",
            "AR",
            "CL",
            "VE",
            "BO",
            "EC",
            "MX",
            "GB",
            "DE",
            "FR",
            "ES",
            "IT",
            "NL",
            "PL",
            "US",
            "CA",
            "IN",
            "AU",
            "JP",
            "SG",
            "KR",
        ]
    )
    assert normalize_location_and_remote(many_codes, "remote") == ("Worldwide", "remote")
    assert normalize_location_and_remote("DE, FR, NL, ES, IT", "remote") == (
        "Europe (5 countries)",
        "remote",
    )
    assert normalize_location_and_remote("Germany, USA, India, Japan", "remote") == (
        "Germany, USA +2 more",
        "remote",
    )

    ts_recent = int(datetime(2026, 11, 15, 10, 0, tzinfo=UTC).timestamp())

    def handler(request: httpx.Request) -> httpx.Response:
        if str(request.url).startswith(ARBEITNOW_URL):
            if "page=2" in str(request.url):
                return httpx.Response(200, json={"data": []})
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "slug": "de-onsite",
                            "company_name": "BerlinCo",
                            "title": "Python Developer",
                            "description": "<p>Python in Munich.</p>",
                            "remote": False,
                            "url": "https://www.arbeitnow.com/jobs/de-onsite",
                            "location": "Munich, Germany",
                            "created_at": ts_recent,
                        },
                        {
                            "slug": "fr-onsite",
                            "company_name": "ParisOnsiteCo",
                            "title": "Python Developer",
                            "description": "<p>Python in Paris.</p>",
                            "remote": False,
                            "url": "https://www.arbeitnow.com/jobs/fr-onsite",
                            "location": "Paris, France",
                            "created_at": ts_recent,
                        },
                        {
                            "slug": "us-remote",
                            "company_name": "USRemoteCo",
                            "title": "Python Developer",
                            "description": "<p>Remote Python.</p>",
                            "remote": True,
                            "url": "https://www.arbeitnow.com/jobs/us-remote",
                            "location": "Remote, USA",
                            "created_at": ts_recent,
                        },
                    ]
                },
            )
        return httpx.Response(200, json={"jobs": [], "stellenangebote": []})

    prefs = SearchPreferences(
        name="DE + Remote EU/USA",
        roles=["Python Developer"],
        locations=["Germany"],
        remote="any",
        remote_locations=["EU", "USA"],
        posted_within_days=30,
    )
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        cands, _, _ = fetch_board_candidates(prefs, client=client, today=date(2026, 11, 17))

    assert [c.company for c in cands] == ["BerlinCo", "USRemoteCo"]
    assert cands[1].location == "USA"
    assert cands[1].remote == "remote"


def test_verify_candidates_excludes_applied_jobs_and_keeps_drafts(tmp_path: Path) -> None:
    repo = TrackerRepo(tmp_path / "tailrd.db")
    applied = repo.add(
        Application(
            company="Acme GmbH",
            role="Python Engineer",
            job_id="A1",
            jd_hash="h1",
            status="applied",
        )
    )
    interview = repo.add(
        Application(
            company="Beta AG",
            role="Backend Developer (m/w/d)",
            job_id="B1",
            jd_hash="h2",
            status="interview",
        )
    )
    draft = repo.add(
        Application(
            company="DraftCo",
            role="Data Engineer",
            job_id="D1",
            jd_hash="h3",
            status="draft",
        )
    )

    pages: dict[str, DownloadedPage | Exception] = {
        "https://jobs.example.com/acme": DownloadedPage(
            body=_jsonld_html(title="Python Engineer (m/w/d)", company="Acme"),
            final_url="https://jobs.example.com/acme",
            content_type="text/html",
        ),
        "https://jobs.example.com/beta-alias": DownloadedPage(
            body=_jsonld_html(title="Backend Developer", company="Beta AG"),
            final_url="https://jobs.example.com/beta-alias",
            content_type="text/html",
        ),
        "https://jobs.example.com/beta-blocked": PageStatusError("Blocked", 403),
        "https://jobs.example.com/draft": DownloadedPage(
            body=_jsonld_html(title="Data Engineer", company="DraftCo"),
            final_url="https://jobs.example.com/draft",
            content_type="text/html",
        ),
        "https://jobs.example.com/fresh": DownloadedPage(
            body=_jsonld_html(title="Staff Engineer", company="FreshCo"),
            final_url="https://jobs.example.com/fresh",
            content_type="text/html",
        ),
    }

    candidates = [
        JobCandidate(
            url="https://jobs.example.com/acme",
            title="Python Engineer (m/w/d)",
            company="Acme",
        ),
        JobCandidate(
            url="https://jobs.example.com/beta-alias",
            title="Platform Role",
            company="Some Alias",
        ),
        JobCandidate(
            url="https://jobs.example.com/beta-blocked",
            title="Backend Developer",
            company="Beta AG",
        ),
        JobCandidate(
            url="https://jobs.example.com/draft",
            title="Data Engineer",
            company="DraftCo",
        ),
        JobCandidate(
            url="https://jobs.example.com/fresh",
            title="Staff Engineer",
            company="FreshCo",
        ),
    ]

    def fake_dl(url: str) -> DownloadedPage:
        item = pages[url]
        if isinstance(item, Exception):
            raise item
        return item

    prefs = SearchPreferences(name="Test", roles=["Engineer"], include_unverified=True)
    verified, unverified, dropped = verify_candidates(
        candidates,
        prefs,
        fake_dl,
        grounding_urls={"https://jobs.example.com/beta-blocked"},
        tracker_repo=repo,
        today=date(2026, 11, 17),
    )

    assert [v.company for v in verified] == ["DraftCo", "FreshCo"]
    assert verified[0].already_tracked_id == draft.id
    assert verified[1].already_tracked_id is None
    assert unverified == []
    dropped_reasons = {d.url: d.reason for d in dropped}
    assert dropped_reasons["https://jobs.example.com/acme"] == f"Already applied (#{applied.id})"
    assert (
        dropped_reasons["https://jobs.example.com/beta-alias"]
        == f"Already applied (#{interview.id})"
    )
    assert (
        dropped_reasons["https://jobs.example.com/beta-blocked"]
        == f"Already applied (#{interview.id})"
    )


def test_verify_candidates_filters_company_size_and_attributes_company_sites() -> None:
    candidates = [
        JobCandidate(
            url="https://smallco.io/careers/dev",
            title="Python Engineer",
            company="SmallCo",
            company_size="small",
        ),
        JobCandidate(
            url="https://jobs.lever.co/midco/123",
            title="Python Engineer",
            company="MidCo",
            company_size="medium",
        ),
        JobCandidate(
            url="https://bigcorp.com/careers/dev",
            title="Python Engineer",
            company="BigCorp",
            company_size="large",
        ),
        JobCandidate(
            url="https://unknownco.com/careers/dev",
            title="Python Engineer",
            company="UnknownCo",
            company_size=None,
        ),
    ]

    def fake_dl(url: str) -> DownloadedPage:
        company = {
            "https://smallco.io/careers/dev": "SmallCo",
            "https://jobs.lever.co/midco/123": "MidCo",
            "https://bigcorp.com/careers/dev": "BigCorp",
            "https://unknownco.com/careers/dev": "UnknownCo",
        }[url]
        return DownloadedPage(
            body=_jsonld_html(title="Python Engineer", company=company),
            final_url=url,
            content_type="text/html",
        )

    prefs = SearchPreferences(
        name="SmallAndMid",
        roles=["Python Engineer"],
        company_sizes=["small", "medium"],
    )
    verified, _, dropped = verify_candidates(candidates, prefs, fake_dl, today=date(2026, 11, 17))
    assert {v.company for v in verified} == {"SmallCo", "MidCo", "UnknownCo"}
    assert all(v.source_attribution == "Company career site" for v in verified)
    assert len(dropped) == 1
    assert dropped[0].company == "BigCorp"
    assert "large" in dropped[0].reason.lower()


def test_verify_candidates_filters_company_type() -> None:
    candidates = [
        JobCandidate(
            url="https://seedco.io/careers/dev",
            title="Python Engineer",
            company="SeedCo",
            company_type="startup",
        ),
        JobCandidate(
            url="https://agency.example/careers/dev",
            title="Python Engineer",
            company="AgencyCo",
            company_type="agency",
        ),
        JobCandidate(
            url="https://unknownco.io/careers/dev",
            title="Python Engineer",
            company="UnknownCo",
            company_type=None,
        ),
    ]

    def fake_dl(url: str) -> DownloadedPage:
        company = {
            "https://seedco.io/careers/dev": "SeedCo",
            "https://agency.example/careers/dev": "AgencyCo",
            "https://unknownco.io/careers/dev": "UnknownCo",
        }[url]
        return DownloadedPage(
            body=_jsonld_html(title="Python Engineer", company=company),
            final_url=url,
            content_type="text/html",
        )

    prefs = SearchPreferences(
        name="StartupsOnly",
        roles=["Python Engineer"],
        company_types=["startup", "scaleup"],
    )
    verified, _, dropped = verify_candidates(candidates, prefs, fake_dl, today=date(2026, 11, 22))
    assert {v.company for v in verified} == {"SeedCo", "UnknownCo"}
    assert next(v for v in verified if v.company == "SeedCo").company_type == "startup"
    assert len(dropped) == 1
    assert dropped[0].company == "AgencyCo"
    assert "agency" in dropped[0].reason.lower()


def test_verify_candidates_prioritizes_company_sites_over_portals() -> None:
    candidates = [
        # Portal result appears first and has a newer date, plus a duplicate of Acme on a portal.
        JobCandidate(
            url="https://www.linkedin.com/jobs/view/111",
            title="Python Engineer",
            company="Acme",
            posted_date=date(2026, 11, 16),
        ),
        JobCandidate(
            url="https://www.stepstone.de/jobs/222",
            title="Backend Engineer",
            company="PortalOnlyCo",
            posted_date=date(2026, 11, 17),
        ),
        JobCandidate(
            url="https://acme.io/careers/python-engineer",
            title="Python Engineer",
            company="Acme",
            posted_date=date(2026, 11, 10),
        ),
    ]

    def fake_dl(url: str) -> DownloadedPage:
        if "stepstone" in url:
            return DownloadedPage(
                body=_jsonld_html(
                    title="Backend Engineer",
                    company="PortalOnlyCo",
                    date_posted="2026-11-17",
                ),
                final_url=url,
                content_type="text/html",
            )
        return DownloadedPage(
            body=_jsonld_html(
                title="Python Engineer",
                company="Acme",
                date_posted="2026-11-10" if "acme.io" in url else "2026-11-16",
            ),
            final_url=url,
            content_type="text/html",
        )

    prefs = SearchPreferences(name="Priority", roles=["Engineer"])
    verified, _, _ = verify_candidates(candidates, prefs, fake_dl, today=date(2026, 11, 17))
    assert [(v.company, v.url) for v in verified] == [
        ("Acme", "https://acme.io/careers/python-engineer"),
        ("PortalOnlyCo", "https://www.stepstone.de/jobs/222"),
    ]
