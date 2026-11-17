"""Free, keyless public job board APIs (Arbeitnow, Remotive, Bundesagentur Jobsuche)."""

from __future__ import annotations

import re
from datetime import UTC, date, datetime
from typing import Any

import httpx

from tailrd.jd.html_text import html_to_text
from tailrd.logging_setup import get_logger
from tailrd.search.models import (
    COUNTRY_NAMES,
    JobCandidate,
    SearchPreferences,
    normalize_location_and_remote,
)

log = get_logger("search.boards")

ARBEITNOW_URL = "https://www.arbeitnow.com/api/job-board-api"
REMOTIVE_URL = "https://remotive.com/api/remote-jobs"
HIMALAYAS_URL = "https://himalayas.app/jobs/api/search"
ARBEITSAGENTUR_URL = "https://rest.arbeitsagentur.de/jobboerse/jobsuche-service/pc/v4/jobs"
ARBEITSAGENTUR_KEY = "jobboerse-jobsuche"
ARBEITSAGENTUR_DETAIL_URL = "https://www.arbeitsagentur.de/jobsuche/jobdetail/{refnr}"

_BOARD_TIMEOUT = 8.0
_DACH_HINTS = (
    "germany",
    "deutschland",
    "berlin",
    "munich",
    "münchen",
    "hamburg",
    "frankfurt",
    "cologne",
    "köln",
    "stuttgart",
    "düsseldorf",
    "leipzig",
    "dresden",
    "austria",
    "österreich",
    "wien",
    "vienna",
    "switzerland",
    "schweiz",
    "zürich",
    "zurich",
)
_EMP_ALIASES: dict[str, tuple[str, ...]] = {
    "full-time": ("full-time", "full time", "fulltime", "full_time", "vollzeit"),
    "part-time": ("part-time", "part time", "parttime", "part_time", "teilzeit"),
    "contract": ("contract", "freelance", "contractor", "befristet"),
    "internship": ("internship", "intern", "praktikum"),
    "working-student": ("working-student", "working student", "werkstudent"),
}


def _norm(text: str) -> str:
    return re.sub(r"\W+", " ", text.casefold()).strip()


def _parse_date(raw: Any) -> date | None:
    if isinstance(raw, (int, float)) and raw > 0:
        try:
            return datetime.fromtimestamp(float(raw), tz=UTC).date()
        except (OSError, OverflowError, ValueError):
            return None
    if isinstance(raw, str) and len(raw.strip()) >= 10:
        try:
            return date.fromisoformat(raw.strip()[:10])
        except ValueError:
            return None
    return None


_EU_COUNTRIES = (
    "eu",
    "europe",
    "european",
    "emea",
    "germany",
    "deutschland",
    "france",
    "netherlands",
    "spain",
    "italy",
    "poland",
    "austria",
    "österreich",
    "sweden",
    "ireland",
    "portugal",
    "belgium",
    "denmark",
    "finland",
    "czech",
    "romania",
    "greece",
    "hungary",
    "croatia",
)
_USA_ALIASES = ("usa", "us", "united states", "north america", "americas")
_WORLD_ALIASES = (
    "worldwide",
    "anywhere",
    "global",
    "international",
    "rest of the world",
    "rest of world",
)


def _location_matches(job_location: str, targets: list[str], *, remote_job: bool = False) -> bool:
    loc_norm = _norm(job_location)
    loc_words = set(loc_norm.split())
    for raw_target in targets:
        t = _norm(raw_target)
        if not t:
            continue
        if t in ("eu", "europe", "european union"):
            if any(c in loc_words or (len(c) > 2 and c in loc_norm) for c in _EU_COUNTRIES):
                return True
            if remote_job and any(w in loc_norm for w in ("worldwide", "anywhere", "global")):
                return True
        elif t in ("usa", "us", "united states"):
            if "us" in loc_words or any(
                a in loc_norm for a in ("usa", "united states", "north america")
            ):
                return True
            if remote_job and any(w in loc_norm for w in ("worldwide", "anywhere", "global")):
                return True
        elif t in _WORLD_ALIASES:
            if remote_job or any(
                w in loc_norm for w in ("worldwide", "anywhere", "global", "international")
            ):
                return True
        elif t in loc_norm:
            return True
    return False


def _matches_location_and_mode(
    *,
    title: str,
    location: str,
    is_remote: bool | None,
    prefs: SearchPreferences,
) -> bool:
    job_is_remote = is_remote is True or "remote" in _norm(f"{title} {location}")
    primary_mode_ok = not (
        (prefs.remote == "remote" and not job_is_remote)
        or (prefs.remote == "onsite" and is_remote is True)
    )

    primary_loc_ok = True if not prefs.locations else _location_matches(location, prefs.locations)
    if primary_mode_ok and primary_loc_ok:
        return True

    # Secondary region rule: allow remote jobs in remote_locations (e.g. EU, USA, Worldwide).
    return bool(
        prefs.remote_locations
        and job_is_remote
        and (
            not location.strip()
            or _location_matches(location, prefs.remote_locations, remote_job=True)
        )
    )


def _matches_prefs(
    *,
    title: str,
    company: str,
    location: str,
    description: str,
    is_remote: bool | None,
    emp_text: str,
    posted: date | None,
    prefs: SearchPreferences,
    today: date,
) -> bool:
    if any(c.casefold() in company.casefold() for c in prefs.exclude_companies):
        return False
    hay_title = _norm(title)
    hay_all = _norm(f"{title} {description}")
    for bad in prefs.exclude_keywords:
        if _norm(bad) in hay_all:
            return False
    if (
        prefs.posted_within_days is not None
        and posted is not None
        and (today - posted).days > prefs.posted_within_days
    ):
        return False

    # Role / keyword matching: require at least one role or keyword match in title/description.
    terms = [*prefs.roles, *prefs.keywords]
    if terms:
        matched = False
        for term in terms:
            nt = _norm(term)
            if not nt:
                continue
            if nt in hay_all:
                matched = True
                break
            words = [w for w in nt.split() if len(w) >= 3]
            if words and all(w in hay_title for w in words):
                matched = True
                break
        if not matched:
            return False

    if not _matches_location_and_mode(
        title=title, location=location, is_remote=is_remote, prefs=prefs
    ):
        return False

    if prefs.employment_types and emp_text.strip():
        emp_low = emp_text.casefold()
        if not any(
            any(alias in emp_low for alias in _EMP_ALIASES.get(et, (et,)))
            for et in prefs.employment_types
        ):
            return False

    return True


def _fetch_arbeitnow(
    client: httpx.Client, prefs: SearchPreferences, today: date
) -> tuple[list[JobCandidate], str | None]:
    candidates: list[JobCandidate] = []
    try:
        for page in (1, 2):
            resp = client.get(ARBEITNOW_URL, params={"page": page})
            resp.raise_for_status()
            payload = resp.json()
            items = payload.get("data") if isinstance(payload, dict) else None
            if not isinstance(items, list) or not items:
                break
            for item in items:
                if not isinstance(item, dict):
                    continue
                url = str(item.get("url") or "").strip()
                title = str(item.get("title") or "").strip()
                company = str(item.get("company_name") or "").strip()
                if not (url and title and company):
                    continue
                location = str(item.get("location") or "").strip()
                raw_desc = str(item.get("description") or "")
                desc = html_to_text(raw_desc) if "<" in raw_desc else raw_desc.strip()
                tags = ", ".join(str(t) for t in (item.get("tags") or []) if t)
                job_types = ", ".join(str(t) for t in (item.get("job_types") or []) if t)
                remote_val = item.get("remote")
                is_remote = bool(remote_val) if isinstance(remote_val, bool) else None
                posted = _parse_date(item.get("created_at"))
                if not _matches_prefs(
                    title=title,
                    company=company,
                    location=location,
                    description=f"{tags} {desc}",
                    is_remote=is_remote,
                    emp_text=job_types,
                    posted=posted,
                    prefs=prefs,
                    today=today,
                ):
                    continue
                clean_loc, clean_mode = normalize_location_and_remote(
                    location, "remote" if is_remote else None
                )
                candidates.append(
                    JobCandidate(
                        url=url,
                        title=title,
                        company=company,
                        location=clean_loc,
                        remote=clean_mode,
                        employment_type=job_types or None,
                        posted_date=posted,
                        source="arbeitnow",
                        description_text=desc,
                        source_attribution="Arbeitnow",
                    )
                )
            if len(candidates) >= prefs.max_results:
                break
    except (httpx.HTTPError, ValueError) as exc:
        log.warning("Arbeitnow API failed: %s", exc)
        return [], "Arbeitnow job board could not be reached right now."
    return candidates[: prefs.max_results], None


def _fetch_remotive(
    client: httpx.Client, prefs: SearchPreferences, today: date
) -> tuple[list[JobCandidate], str | None]:
    if prefs.remote in ("onsite", "hybrid") and not prefs.remote_locations:
        return [], None
    query = (
        prefs.roles[0] if prefs.roles else (prefs.keywords[0] if prefs.keywords else "")
    ).strip()
    params: dict[str, str | int] = {"limit": 25}
    if query:
        params["search"] = query
    try:
        resp = client.get(REMOTIVE_URL, params=params)
        resp.raise_for_status()
        payload = resp.json()
        items = payload.get("jobs") if isinstance(payload, dict) else None
        if not isinstance(items, list):
            return [], None
    except (httpx.HTTPError, ValueError) as exc:
        log.warning("Remotive API failed: %s", exc)
        return [], "Remotive job board could not be reached right now."

    candidates: list[JobCandidate] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        url = str(item.get("url") or "").strip()
        title = str(item.get("title") or "").strip()
        company = str(item.get("company_name") or "").strip()
        if not (url and title and company):
            continue
        location = str(item.get("candidate_required_location") or "").strip()
        raw_desc = str(item.get("description") or "")
        desc = html_to_text(raw_desc) if "<" in raw_desc else raw_desc.strip()
        job_type = str(item.get("job_type") or "").strip()
        posted = _parse_date(item.get("publication_date"))
        if not _matches_prefs(
            title=title,
            company=company,
            location=location,
            description=desc,
            is_remote=True,
            emp_text=job_type,
            posted=posted,
            prefs=prefs,
            today=today,
        ):
            continue
        clean_loc, clean_mode = normalize_location_and_remote(location, "remote")
        candidates.append(
            JobCandidate(
                url=url,
                title=title,
                company=company,
                location=clean_loc or "Worldwide",
                remote=clean_mode or "remote",
                employment_type=job_type or None,
                posted_date=posted,
                source="remotive",
                description_text=desc,
                source_attribution="Remotive",
            )
        )
    return candidates[: prefs.max_results], None


def _should_query_arbeitsagentur(prefs: SearchPreferences) -> bool:
    if "de" in prefs.languages:
        return True
    if not prefs.locations:
        return not prefs.languages
    joined = " ".join(prefs.locations).casefold()
    return any(h in joined for h in _DACH_HINTS)


def _fetch_arbeitsagentur(
    client: httpx.Client, prefs: SearchPreferences, today: date
) -> tuple[list[JobCandidate], str | None]:
    if not _should_query_arbeitsagentur(prefs):
        return [], None
    query = " ".join([*prefs.roles[:2], *prefs.keywords[:2]]).strip()
    params: dict[str, str | int] = {
        "page": 1,
        "size": min(25, prefs.max_results * 2),
        "angebotsart": 1,
    }
    if query:
        params["was"] = query
    if prefs.locations:
        params["wo"] = prefs.locations[0]
    if prefs.posted_within_days is not None:
        params["veroeffentlichtseit"] = min(100, prefs.posted_within_days)
    try:
        resp = client.get(
            ARBEITSAGENTUR_URL,
            params=params,
            headers={"X-API-Key": ARBEITSAGENTUR_KEY},
        )
        resp.raise_for_status()
        payload = resp.json()
        items = payload.get("stellenangebote") if isinstance(payload, dict) else None
        if not isinstance(items, list):
            return [], None
    except (httpx.HTTPError, ValueError) as exc:
        log.warning("Arbeitsagentur Jobsuche API failed: %s", exc)
        return [], "Bundesagentur für Arbeit Jobsuche could not be reached right now."

    candidates: list[JobCandidate] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        refnr = str(item.get("refnr") or "").strip()
        ext_url = str(item.get("externeUrl") or "").strip()
        url = ext_url or (ARBEITSAGENTUR_DETAIL_URL.format(refnr=refnr) if refnr else "")
        title = str(item.get("titel") or item.get("beruf") or "").strip()
        company = str(item.get("arbeitgeber") or "").strip()
        if not (url and title and company):
            continue
        ort_raw = item.get("arbeitsort")
        ort_obj = ort_raw if isinstance(ort_raw, dict) else {}
        ort_parts = [
            str(ort_obj.get("ort") or "").strip(),
            str(ort_obj.get("region") or "").strip(),
            str(ort_obj.get("land") or "").strip(),
        ]
        location = ", ".join(dict.fromkeys(p for p in ort_parts if p))
        posted = _parse_date(item.get("aktuelleVeroeffentlichungsdatum"))
        if not _matches_prefs(
            title=title,
            company=company,
            location=location,
            description=str(item.get("beruf") or ""),
            is_remote=None,
            emp_text="",
            posted=posted,
            prefs=prefs,
            today=today,
        ):
            continue
        clean_loc, clean_mode = normalize_location_and_remote(location, None)
        candidates.append(
            JobCandidate(
                url=url,
                title=title,
                company=company,
                location=clean_loc,
                remote=clean_mode,
                employment_type=None,
                posted_date=posted,
                source="arbeitsagentur",
                description_text="",
                source_attribution="Bundesagentur für Arbeit",
            )
        )
    return candidates[: prefs.max_results], None


def _himalayas_locations(raw: Any) -> str:
    if not isinstance(raw, list):
        return ""
    names: list[str] = []
    for entry in raw:
        if isinstance(entry, str) and entry.strip():
            code = entry.strip()
            names.append(COUNTRY_NAMES.get(code.upper(), code) if len(code) == 2 else code)
        elif isinstance(entry, dict):
            name = str(entry.get("name") or "").strip()
            if not name:
                code = str(entry.get("alpha2") or "").strip().upper()
                name = COUNTRY_NAMES.get(code, code)
            if name:
                names.append(name)
    return ", ".join(dict.fromkeys(names))


def _fetch_himalayas(
    client: httpx.Client, prefs: SearchPreferences, today: date
) -> tuple[list[JobCandidate], str | None]:
    if prefs.remote in ("onsite", "hybrid") and not prefs.remote_locations:
        return [], None
    query = (
        prefs.roles[0] if prefs.roles else (prefs.keywords[0] if prefs.keywords else "")
    ).strip()
    params: dict[str, str | int] = {"page": 1}
    if query:
        params["keyword"] = query
    try:
        resp = client.get(HIMALAYAS_URL, params=params)
        resp.raise_for_status()
        payload = resp.json()
        items = payload.get("jobs") if isinstance(payload, dict) else None
        if not isinstance(items, list):
            return [], None
    except (httpx.HTTPError, ValueError) as exc:
        log.warning("Himalayas API failed: %s", exc)
        return [], "Himalayas job board could not be reached right now."

    candidates: list[JobCandidate] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        url = str(item.get("applicationLink") or item.get("guid") or "").strip()
        title = str(item.get("title") or "").strip()
        company = str(item.get("companyName") or "").strip()
        if not (url and title and company):
            continue
        expiry = _parse_date(item.get("expiryDate"))
        if expiry is not None and expiry < today:
            continue
        location = _himalayas_locations(item.get("locationRestrictions"))
        raw_desc = str(item.get("description") or item.get("excerpt") or "")
        desc = html_to_text(raw_desc) if "<" in raw_desc else raw_desc.strip()
        emp_type = str(item.get("employmentType") or "").strip()
        posted = _parse_date(item.get("pubDate"))
        if not _matches_prefs(
            title=title,
            company=company,
            location=location,
            description=desc,
            is_remote=True,
            emp_text=emp_type,
            posted=posted,
            prefs=prefs,
            today=today,
        ):
            continue
        clean_loc, clean_mode = normalize_location_and_remote(location, "remote")
        candidates.append(
            JobCandidate(
                url=url,
                title=title,
                company=company,
                location=clean_loc or "Worldwide",
                remote=clean_mode or "remote",
                employment_type=emp_type or None,
                posted_date=posted,
                source="himalayas",
                description_text=desc,
                source_attribution="Himalayas",
            )
        )
    return candidates[: prefs.max_results], None


def fetch_board_candidates(
    prefs: SearchPreferences,
    *,
    client: httpx.Client | None = None,
    proxy: str = "",
    today: date | None = None,
) -> tuple[list[JobCandidate], list[str], list[str]]:
    """Query free, keyless public job board APIs. Returns (candidates, warnings, board_names)."""
    day = today or date.today()
    own = client is None
    http = client or httpx.Client(
        timeout=_BOARD_TIMEOUT,
        proxy=proxy or None,
        headers={"User-Agent": "Tailrd/0.1 (job search assistant)"},
    )
    all_candidates: list[JobCandidate] = []
    warnings: list[str] = []
    checked: list[str] = []
    try:
        for name, fn in (
            ("Arbeitnow", _fetch_arbeitnow),
            ("Remotive", _fetch_remotive),
            ("Himalayas", _fetch_himalayas),
            ("Bundesagentur Jobsuche", _fetch_arbeitsagentur),
        ):
            rows, warn = fn(http, prefs, day)
            if warn:
                warnings.append(warn)
            else:
                checked.append(name)
            all_candidates.extend(rows)
    finally:
        if own:
            http.close()
    return all_candidates, warnings, checked
