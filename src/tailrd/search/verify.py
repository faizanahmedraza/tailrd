"""Plain-code verification, filtering, and deduplication of job candidates."""

from __future__ import annotations

import re
from collections.abc import Callable
from contextlib import suppress
from datetime import date
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from tailrd.errors import BadLinkError, JdFetchError, PageStatusError
from tailrd.jd.fetcher import DownloadedPage
from tailrd.jd.html_text import find_jobposting, flatten_ld
from tailrd.jd.slug import role_key
from tailrd.lang.detect import detect_language
from tailrd.models.application import Application
from tailrd.profile.dateparse import MONTHS
from tailrd.search.models import (
    COMPANY_SITE_ATTRIBUTION,
    COUNTRY_NAMES,
    DroppedCandidate,
    JobCandidate,
    SearchPreferences,
    SearchRun,
    VerificationStatus,
    VerifiedJob,
    is_company_career_url,
    normalize_location_and_remote,
)
from tailrd.tracker.lookup import company_key
from tailrd.tracker.repo import TrackerRepo

Downloader = Callable[[str], DownloadedPage]

_TRACKING_PARAMS = frozenset(
    {
        "utm_source",
        "utm_medium",
        "utm_campaign",
        "utm_term",
        "utm_content",
        "fbclid",
        "gclid",
        "gh_src",
        "ref",
        "trk",
        "source",
    }
)
_CLOSED_PHRASES = (
    "no longer accepting applications",
    "this job is no longer available",
    "job is no longer available",
    "position has been filled",
    "this job has expired",
    "this position has been closed",
    "posting has closed",
    "stelle ist nicht mehr verfügbar",
    "stellenangebot nicht mehr verfügbar",
    "anzeige ist nicht mehr aktiv",
    "bewerbungsfrist abgelaufen",
    "diese stelle ist bereits besetzt",
)
_LEGAL_SUFFIXES = frozenset(
    {"gmbh", "ag", "se", "inc", "llc", "ltd", "corp", "co", "kg", "ug", "mbh", "sarl", "bv", "nv"}
)
_ROLE_STOPWORDS = frozenset(
    {"and", "or", "the", "for", "with", "in", "at", "of", "to", "m", "w", "d", "f", "und", "für"}
)
_RANK: dict[VerificationStatus, int] = {"verified": 3, "checked": 2, "unverified": 1}


def canonical_url(url: str) -> str:
    """Normalise a job URL for deduplication by removing tracking parameters and trailing slashes."""
    parts = urlsplit(url.strip())
    kept = [(k, v) for k, v in parse_qsl(parts.query) if k.lower() not in _TRACKING_PARAMS]
    path = parts.path.rstrip("/") or "/"
    return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), path, urlencode(kept), ""))


def _norm(text: str) -> str:
    return re.sub(r"\W+", " ", text.casefold()).strip()


def _host_of(url: str) -> str:
    return (urlsplit(url).hostname or "").lower()


def _site_matches(host: str, pattern: str) -> bool:
    p = pattern.strip().lower().lstrip(".")
    return bool(p) and (host == p or host.endswith(f".{p}"))


def _parse_iso_date(value: object) -> date | None:
    text = flatten_ld(value).strip()
    if len(text) >= 10:
        try:
            return date.fromisoformat(text[:10])
        except ValueError:
            return None
    return None


_MONTH = "|".join(sorted(MONTHS, key=len, reverse=True))
_DEADLINE = re.compile(
    r"(?:\bdeadline\b|closing date|\bapply (?:by|before|until)|applications? (?:close|due|until)|"
    r"bewerbungsfrist|bewerbungsschluss|\bbewerb(?:en sie sich|ungen|ung)? bis|bewirb dich bis)"
    r"[^\w.!?]{0,5}(?:[^\W\d]+[^\w.!?]+){0,3}?"
    r"(?:(?P<iso>\d{4}-\d\d-\d\d)|(?P<d1>\d{1,2})[./](?P<m1>\d{1,2})[./](?P<y1>20\d\d|\d\d)\b|"
    rf"(?P<d2>\d{{1,2}})(?:\.|st|nd|rd|th)?\s+(?P<m2>{_MONTH})\.?,?\s+(?P<y2>20\d\d)|"
    rf"(?P<m3>{_MONTH})\.?\s+(?P<d3>\d{{1,2}})(?:st|nd|rd|th)?,?\s+(?P<y3>20\d\d))"
)


def last_deadline(text: str) -> date | None:
    """The latest application deadline a posting names with its year, or None. The latest, because
    a page can list other jobs too."""
    found: list[date] = []
    for m in _DEADLINE.finditer(text.casefold()):
        if m["iso"]:
            options = [m["iso"].split("-")]
        elif m["d1"]:
            year = m["y1"] if len(m["y1"]) == 4 else f"20{m['y1']}"
            # "03/04/2026" can be March or April: both are tried and the later one counts.
            options = [[year, m["m1"], m["d1"]], [year, m["d1"], m["m1"]]]
            options = options if "/" in m[0] else options[:1]
        else:
            n = "2" if m["d2"] else "3"
            options = [[m[f"y{n}"], str(MONTHS[m[f"m{n}"]]), m[f"d{n}"]]]
        for year, month, day in options:
            with suppress(ValueError):  # "31.02.2026" is no date
                found.append(date(int(year), int(month), int(day)))
    return max(found, default=None)


def closed_reason(page: DownloadedPage, today: date) -> str | None:
    """Why the posting on this page is closed, or None when nothing says so."""
    lowered = page.to_text().casefold()
    if any(phrase in lowered for phrase in _CLOSED_PHRASES):
        return "Job posting is closed"
    deadline = last_deadline(lowered)
    if deadline is not None and deadline < today:
        return f"The application deadline was {deadline.isoformat()}"
    posting = find_jobposting(page.body) if page.content_type != "text/plain" else None
    valid_through = _parse_iso_date(posting.get("validThrough")) if posting else None
    if valid_through is not None and valid_through < today:
        return "Listing expired (validThrough)"
    return None


def text_matches_job(page_text: str, title: str, company: str) -> bool:
    hay = _norm(page_text)
    comp_tokens = [t for t in _norm(company).split() if len(t) >= 2 and t not in _LEGAL_SUFFIXES]
    if comp_tokens:
        if not any(t in hay for t in comp_tokens):
            return False
    elif _norm(company) not in hay:
        return False

    role_tokens = [t for t in _norm(title).split() if len(t) >= 3 and t not in _ROLE_STOPWORDS]
    if not role_tokens:
        return True
    hits = sum(1 for t in role_tokens if t in hay)
    needed = 1 if len(role_tokens) <= 2 else max(2, (len(role_tokens) + 1) // 2)
    return hits >= needed


def _pre_filter_reason(cand: JobCandidate, prefs: SearchPreferences, today: date) -> str | None:
    if any(c.casefold() in cand.company.casefold() for c in prefs.exclude_companies):
        return "Excluded company"
    host = _host_of(cand.url)
    if prefs.exclude_sites and any(_site_matches(host, s) for s in prefs.exclude_sites):
        return "Excluded site"
    if prefs.include_sites and not any(_site_matches(host, s) for s in prefs.include_sites):
        return "Not in allowed sites"
    title_norm = _norm(cand.title)
    for bad in prefs.exclude_keywords:
        if _norm(bad) in title_norm:
            return f"Excluded keyword '{bad}'"
    if (
        prefs.posted_within_days is not None
        and cand.posted_date is not None
        and (today - cand.posted_date).days > prefs.posted_within_days
    ):
        return f"Posted more than {prefs.posted_within_days} days ago"
    if prefs.company_sizes and cand.company_size and cand.company_size not in prefs.company_sizes:
        return f"Company size ({cand.company_size}) not in your preferences"
    if prefs.company_types and cand.company_type and cand.company_type not in prefs.company_types:
        return f"Company type ({cand.company_type}) not in your preferences"
    return None


def _attribution(cand: JobCandidate, final_url: str) -> str:
    """Board name for board results; 'Company career site' when the page is on the company's site."""
    if cand.source_attribution:
        return cand.source_attribution
    return COMPANY_SITE_ATTRIBUTION if is_company_career_url(final_url) else ""


def _unverified_from_block(
    cand: JobCandidate,
    reason: str,
    grounding_urls: set[str],
    tracked_apps: list[Application],
) -> VerifiedJob | None:
    is_grounded = (
        cand.source != "web_search"
        or canonical_url(cand.url) in {canonical_url(u) for u in grounding_urls}
        or cand.url in grounding_urls
    )
    if not is_grounded:
        return None
    tracked = match_tracked_application(tracked_apps, cand.company, cand.title)
    clean_loc, clean_mode = normalize_location_and_remote(cand.location, cand.remote)
    return VerifiedJob(
        url=cand.url,
        company=cand.company,
        role_title=cand.title,
        location=clean_loc,
        remote=clean_mode,
        employment_type=cand.employment_type,
        posted_date=cand.posted_date,
        verification="unverified",
        verification_note=reason,
        source=cand.source,
        source_attribution=_attribution(cand, cand.url),
        page_text=cand.description_text,
        already_tracked_id=tracked.id if tracked else None,
        company_size=cand.company_size,
        company_type=cand.company_type,
    )


def _company_key(company: str) -> str:
    return company_key(company)


def match_tracked_application(
    apps: list[Application], company: str, role: str
) -> Application | None:
    """Return the most recent matching tracker Application, preferring non-draft entries."""
    ckey = _company_key(company)
    rkey = role_key(role)
    if not (ckey and rkey):
        return None
    matches = [a for a in apps if _company_key(a.company) == ckey and role_key(a.role) == rkey]
    if not matches:
        return None
    for app in matches:
        if app.status != "draft":
            return app
    return matches[0]


def exclude_applied_from_run(run: SearchRun, apps: list[Application]) -> SearchRun:
    """Filter out jobs already applied to from cached search results and unverified links."""
    if not apps:
        return run
    kept_results: list[VerifiedJob] = []
    kept_unverified: list[VerifiedJob] = []
    dropped = list(run.dropped)
    dropped_urls = {canonical_url(d.url) for d in dropped}

    for bucket, target in ((run.results, kept_results), (run.unverified, kept_unverified)):
        for job in bucket:
            match = match_tracked_application(apps, job.company, job.role_title)
            if match is not None and match.status != "draft":
                curl = canonical_url(job.url)
                if curl not in dropped_urls:
                    dropped.append(
                        DroppedCandidate(
                            url=job.url,
                            title=job.role_title,
                            company=job.company,
                            reason=f"Already applied (#{match.id})",
                        )
                    )
                    dropped_urls.add(curl)
                continue
            if match is not None and job.already_tracked_id != match.id:
                job = job.model_copy(update={"already_tracked_id": match.id})
            target.append(job)

    return run.model_copy(
        update={"results": kept_results, "unverified": kept_unverified, "dropped": dropped}
    )


def _place_from_ld_node(node: object) -> str:
    if isinstance(node, dict):
        addr = node.get("address")
        if isinstance(addr, dict):
            city = flatten_ld(addr.get("addressLocality")).strip()
            region = flatten_ld(addr.get("addressRegion")).strip()
            country = flatten_ld(addr.get("addressCountry")).strip()
            if len(country) == 2 and country.isupper():
                country = COUNTRY_NAMES.get(country, country)
            parts = [p for p in (city or region, country) if p]
            if parts:
                return ", ".join(dict.fromkeys(parts))
        return flatten_ld(node).strip()
    return flatten_ld(node).strip() if node is not None else ""


def _extract_ld_location(posting: dict[str, object]) -> tuple[str | None, str | None]:
    loc_val = posting.get("jobLocation")
    raw_place = ""
    if isinstance(loc_val, list):
        places = [_place_from_ld_node(item) for item in loc_val]
        raw_place = ", ".join(p for p in places if p)
    elif loc_val is not None:
        raw_place = _place_from_ld_node(loc_val)
    loc_type = flatten_ld(posting.get("jobLocationType")).casefold()
    raw_mode = "remote" if "telecommute" in loc_type else None
    if not raw_place:
        applicant_locs = flatten_ld(posting.get("applicantLocationRequirements")).strip()
        if applicant_locs:
            raw_place = applicant_locs
    return normalize_location_and_remote(raw_place, raw_mode)


def _verify_one(
    cand: JobCandidate,
    prefs: SearchPreferences,
    downloader: Downloader,
    grounding_urls: set[str],
    tracked_apps: list[Application],
    today: date,
) -> tuple[VerifiedJob | None, DroppedCandidate | None]:
    if reason := _pre_filter_reason(cand, prefs, today):
        return None, DroppedCandidate(
            url=cand.url, title=cand.title, company=cand.company, reason=reason
        )
    cand_tracked = match_tracked_application(tracked_apps, cand.company, cand.title)
    if cand_tracked is not None and cand_tracked.status != "draft":
        return None, DroppedCandidate(
            url=cand.url,
            title=cand.title,
            company=cand.company,
            reason=f"Already applied (#{cand_tracked.id})",
        )

    try:
        page = downloader(cand.url)
    except BadLinkError:
        return None, DroppedCandidate(
            url=cand.url,
            title=cand.title,
            company=cand.company,
            reason="Invalid or unreachable link",
        )
    except PageStatusError as exc:
        if exc.status in (404, 410):
            return None, DroppedCandidate(
                url=cand.url,
                title=cand.title,
                company=cand.company,
                reason=f"Listing not found (HTTP {exc.status})",
            )
        unv = _unverified_from_block(
            cand, f"Site blocked automated check (HTTP {exc.status})", grounding_urls, tracked_apps
        )
        if unv is not None:
            return unv, None
        return None, DroppedCandidate(
            url=cand.url,
            title=cand.title,
            company=cand.company,
            reason=f"Page blocked (HTTP {exc.status}) and not grounded",
        )
    except JdFetchError:
        unv = _unverified_from_block(
            cand,
            "Page could not be read automatically (login or JS required)",
            grounding_urls,
            tracked_apps,
        )
        if unv is not None:
            return unv, None
        return None, DroppedCandidate(
            url=cand.url,
            title=cand.title,
            company=cand.company,
            reason="Page could not be opened",
        )

    final_host = _host_of(page.final_url)
    if prefs.exclude_sites and any(_site_matches(final_host, s) for s in prefs.exclude_sites):
        return None, DroppedCandidate(
            url=page.final_url,
            title=cand.title,
            company=cand.company,
            reason="Excluded site after redirect",
        )

    text = page.to_text()
    if reason := closed_reason(page, today):
        return None, DroppedCandidate(
            url=page.final_url, title=cand.title, company=cand.company, reason=reason
        )
    for bad in prefs.exclude_keywords:
        if _norm(bad) in _norm(text):
            return None, DroppedCandidate(
                url=page.final_url,
                title=cand.title,
                company=cand.company,
                reason=f"Contains excluded keyword '{bad}'",
            )

    if len(prefs.languages) == 1:
        det = detect_language(text)
        if det.confidence >= 0.4 and det.lang != prefs.languages[0]:
            return None, DroppedCandidate(
                url=page.final_url,
                title=cand.title,
                company=cand.company,
                reason=f"Language mismatch ({det.lang})",
            )

    posting = find_jobposting(page.body) if page.content_type != "text/plain" else None
    if posting is not None:
        title = flatten_ld(posting.get("title")).strip() or cand.title
        company = flatten_ld(posting.get("hiringOrganization")).strip() or cand.company
        ld_loc, ld_mode = _extract_ld_location(posting)
        cand_loc, cand_mode = normalize_location_and_remote(cand.location, cand.remote)
        location = ld_loc or cand_loc
        remote_mode = ld_mode or cand_mode
        emp_type = flatten_ld(posting.get("employmentType")).strip() or cand.employment_type
        posted_date = _parse_iso_date(posting.get("datePosted")) or cand.posted_date
        valid_through = _parse_iso_date(posting.get("validThrough"))
        if any(c.casefold() in company.casefold() for c in prefs.exclude_companies):
            return None, DroppedCandidate(
                url=page.final_url, title=title, company=company, reason="Excluded company"
            )
        if (
            prefs.posted_within_days is not None
            and posted_date is not None
            and (today - posted_date).days > prefs.posted_within_days
        ):
            return None, DroppedCandidate(
                url=page.final_url,
                title=title,
                company=company,
                reason=f"Posted more than {prefs.posted_within_days} days ago",
            )
        ld_tracked = match_tracked_application(tracked_apps, company, title)
        if ld_tracked is not None and ld_tracked.status != "draft":
            return None, DroppedCandidate(
                url=page.final_url,
                title=title,
                company=company,
                reason=f"Already applied (#{ld_tracked.id})",
            )
        return (
            VerifiedJob(
                url=page.final_url,
                company=company,
                role_title=title,
                location=location,
                remote=remote_mode,
                employment_type=emp_type,
                posted_date=posted_date,
                valid_through=valid_through,
                verification="verified",
                verification_note="Verified from page job posting data",
                source=cand.source,
                source_attribution=_attribution(cand, page.final_url),
                page_text=text,
                already_tracked_id=ld_tracked.id if ld_tracked else None,
                company_size=cand.company_size,
                company_type=cand.company_type,
            ),
            None,
        )

    if not text_matches_job(text, cand.title, cand.company):
        return None, DroppedCandidate(
            url=page.final_url,
            title=cand.title,
            company=cand.company,
            reason="Page text did not match the job title and company",
        )
    clean_loc, clean_mode = normalize_location_and_remote(cand.location, cand.remote)
    return (
        VerifiedJob(
            url=page.final_url,
            company=cand.company,
            role_title=cand.title,
            location=clean_loc,
            remote=clean_mode,
            employment_type=cand.employment_type,
            posted_date=cand.posted_date,
            verification="checked",
            verification_note="Page opened and matched role and company",
            source=cand.source,
            source_attribution=_attribution(cand, page.final_url),
            page_text=text,
            already_tracked_id=cand_tracked.id if cand_tracked else None,
            company_size=cand.company_size,
            company_type=cand.company_type,
        ),
        None,
    )


def _is_company_site(job: VerifiedJob) -> int:
    return (
        1
        if job.source_attribution == COMPANY_SITE_ATTRIBUTION or is_company_career_url(job.url)
        else 0
    )


def verify_candidates(
    candidates: list[JobCandidate],
    prefs: SearchPreferences,
    downloader: Downloader,
    *,
    grounding_urls: set[str] | None = None,
    tracker_repo: TrackerRepo | None = None,
    today: date | None = None,
) -> tuple[list[VerifiedJob], list[VerifiedJob], list[DroppedCandidate]]:
    """Verify, filter, and deduplicate candidates. Returns (verified_or_checked, unverified, dropped)."""
    day = today or date.today()
    sources = grounding_urls or set()
    tracked_apps = tracker_repo.list_all() if tracker_repo is not None else []
    seen_urls: set[str] = set()
    by_job_key: dict[tuple[str, str], VerifiedJob] = {}
    dropped: list[DroppedCandidate] = []

    for cand in candidates:
        curl = canonical_url(cand.url)
        if curl in seen_urls:
            continue
        seen_urls.add(curl)
        job, drop = _verify_one(cand, prefs, downloader, sources, tracked_apps, day)
        if drop is not None:
            dropped.append(drop)
            continue
        if job is None:
            continue
        # Deduplicate after redirect resolution too, preferring company career sites over portals.
        final_curl = canonical_url(job.url)
        key = (_norm(job.company), _norm(job.role_title))
        existing = by_job_key.get(key)
        if existing is None or (_RANK[job.verification], _is_company_site(job)) > (
            _RANK[existing.verification],
            _is_company_site(existing),
        ):
            by_job_key[key] = job
            seen_urls.add(final_curl)

    all_kept = list(by_job_key.values())
    all_kept.sort(
        key=lambda j: (
            _RANK[j.verification],
            _is_company_site(j),
            j.posted_date.toordinal() if j.posted_date else 0,
        ),
        reverse=True,
    )
    verified = [j for j in all_kept if j.verification in ("verified", "checked")][
        : prefs.max_results
    ]
    unverified = [j for j in all_kept if j.verification == "unverified"][: prefs.max_results]
    return verified, unverified, dropped
