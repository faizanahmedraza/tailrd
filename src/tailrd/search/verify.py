"""Plain-code verification, filtering, and deduplication of job candidates."""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import date
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from tailrd.errors import BadLinkError, JdFetchError, PageStatusError
from tailrd.jd.fetcher import DownloadedPage
from tailrd.jd.html_text import find_jobposting, flatten_ld
from tailrd.lang.detect import detect_language
from tailrd.search.models import (
    COUNTRY_NAMES,
    DroppedCandidate,
    JobCandidate,
    SearchPreferences,
    VerificationStatus,
    VerifiedJob,
    normalize_location_and_remote,
)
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


def _text_matches_job(page_text: str, title: str, company: str) -> bool:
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
    return None


def _unverified_from_block(
    cand: JobCandidate,
    reason: str,
    grounding_urls: set[str],
    tracker_repo: TrackerRepo | None,
) -> VerifiedJob | None:
    is_grounded = (
        cand.source != "web_search"
        or canonical_url(cand.url) in {canonical_url(u) for u in grounding_urls}
        or cand.url in grounding_urls
    )
    if not is_grounded:
        return None
    tracked_id = _tracked_id(tracker_repo, cand.company, cand.title)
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
        source_attribution=cand.source_attribution,
        page_text=cand.description_text,
        already_tracked_id=tracked_id,
    )


def _tracked_id(repo: TrackerRepo | None, company: str, role: str) -> int | None:
    if repo is None:
        return None
    matches = repo.find_by_company_role(company, role)
    return matches[0].id if matches else None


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
    tracker_repo: TrackerRepo | None,
    today: date,
) -> tuple[VerifiedJob | None, DroppedCandidate | None]:
    if reason := _pre_filter_reason(cand, prefs, today):
        return None, DroppedCandidate(
            url=cand.url, title=cand.title, company=cand.company, reason=reason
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
            cand, f"Site blocked automated check (HTTP {exc.status})", grounding_urls, tracker_repo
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
            tracker_repo,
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
    lowered = text.casefold()
    if any(phrase in lowered for phrase in _CLOSED_PHRASES):
        return None, DroppedCandidate(
            url=page.final_url,
            title=cand.title,
            company=cand.company,
            reason="Job posting is closed",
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
        if valid_through is not None and valid_through < today:
            return None, DroppedCandidate(
                url=page.final_url,
                title=title,
                company=company,
                reason="Listing expired (validThrough)",
            )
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
                source_attribution=cand.source_attribution,
                page_text=text,
                already_tracked_id=_tracked_id(tracker_repo, company, title),
            ),
            None,
        )

    if not _text_matches_job(text, cand.title, cand.company):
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
            source_attribution=cand.source_attribution,
            page_text=text,
            already_tracked_id=_tracked_id(tracker_repo, cand.company, cand.title),
        ),
        None,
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
    seen_urls: set[str] = set()
    by_job_key: dict[tuple[str, str], VerifiedJob] = {}
    dropped: list[DroppedCandidate] = []

    for cand in candidates:
        curl = canonical_url(cand.url)
        if curl in seen_urls:
            continue
        seen_urls.add(curl)
        job, drop = _verify_one(cand, prefs, downloader, sources, tracker_repo, day)
        if drop is not None:
            dropped.append(drop)
            continue
        if job is None:
            continue
        # Deduplicate after redirect resolution too.
        final_curl = canonical_url(job.url)
        key = (_norm(job.company), _norm(job.role_title))
        existing = by_job_key.get(key)
        if existing is None or _RANK[job.verification] > _RANK[existing.verification]:
            by_job_key[key] = job
            seen_urls.add(final_curl)

    all_kept = list(by_job_key.values())
    all_kept.sort(
        key=lambda j: (
            _RANK[j.verification],
            j.posted_date.toordinal() if j.posted_date else 0,
        ),
        reverse=True,
    )
    verified = [j for j in all_kept if j.verification in ("verified", "checked")][
        : prefs.max_results
    ]
    unverified = [j for j in all_kept if j.verification == "unverified"][: prefs.max_results]
    return verified, unverified, dropped
