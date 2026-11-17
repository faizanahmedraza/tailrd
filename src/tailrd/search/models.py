"""Typed models for job search preferences, candidates, and verified results."""

from __future__ import annotations

import re
from datetime import date, datetime
from typing import Literal

from pydantic import Field, field_validator, model_validator

from tailrd.models.base import TailrdModel

RemotePreference = Literal["any", "remote", "hybrid", "onsite"]
EmploymentType = Literal["full-time", "part-time", "contract", "internship", "working-student"]
SeniorityLevel = Literal["intern", "junior", "mid", "senior", "lead"]
VerificationStatus = Literal["verified", "checked", "unverified"]
ResultSource = Literal["web_search", "arbeitnow", "remotive", "arbeitsagentur", "himalayas"]

REMOTE_CHOICES: tuple[tuple[RemotePreference, str], ...] = (
    ("any", "Any (remote, hybrid or on-site)"),
    ("remote", "Remote only"),
    ("hybrid", "Hybrid"),
    ("onsite", "On-site"),
)
EMPLOYMENT_CHOICES: tuple[tuple[EmploymentType, str], ...] = (
    ("full-time", "Full-time"),
    ("part-time", "Part-time"),
    ("contract", "Contract / Freelance"),
    ("internship", "Internship"),
    ("working-student", "Working student (Werkstudent)"),
)
SENIORITY_CHOICES: tuple[tuple[SeniorityLevel, str], ...] = (
    ("intern", "Intern"),
    ("junior", "Junior"),
    ("mid", "Mid-level"),
    ("senior", "Senior"),
    ("lead", "Lead / Staff"),
)


def _clean_list(values: object) -> list[str]:
    if not isinstance(values, list):
        return []
    seen: set[str] = set()
    out: list[str] = []
    for raw in values:
        item = str(raw).strip()
        if item and item.casefold() not in seen:
            seen.add(item.casefold())
            out.append(item)
    return out


class SearchPreferences(TailrdModel):
    name: str = Field(default="Default", min_length=1, max_length=60)
    roles: list[str] = Field(default_factory=list)
    keywords: list[str] = Field(default_factory=list)
    exclude_keywords: list[str] = Field(default_factory=list)
    locations: list[str] = Field(default_factory=list)
    remote_locations: list[str] = Field(default_factory=list)
    remote: RemotePreference = "any"
    employment_types: list[EmploymentType] = Field(default_factory=list)
    seniority: list[SeniorityLevel] = Field(default_factory=list)
    languages: list[Literal["en", "de"]] = Field(default_factory=list)
    posted_within_days: int | None = Field(default=30, ge=1, le=365)
    exclude_companies: list[str] = Field(default_factory=list)
    include_sites: list[str] = Field(default_factory=list)
    exclude_sites: list[str] = Field(default_factory=list)
    include_job_boards: bool = True
    include_unverified: bool = False
    max_results: int = Field(default=25, ge=1, le=50)

    @field_validator("name", mode="before")
    @classmethod
    def _strip_name(cls, v: object) -> str:
        return str(v).strip()

    @field_validator(
        "roles",
        "keywords",
        "exclude_keywords",
        "locations",
        "remote_locations",
        "exclude_companies",
        "include_sites",
        "exclude_sites",
        mode="before",
    )
    @classmethod
    def _clean_terms(cls, v: object) -> list[str]:
        return _clean_list(v)


_MODE_TOKEN = re.compile(
    r"\b(?:100%\s*remote|fully\s*remote|work\s*from\s*home|remote|hybrid|on[- ]?site|wfh)\b",
    re.IGNORECASE,
)
_WORLDWIDE_ALIASES = frozenset({"worldwide", "anywhere", "global", "international"})
_EU_SET = frozenset(
    {
        "AT",
        "BE",
        "BG",
        "CH",
        "CY",
        "CZ",
        "DE",
        "DK",
        "EE",
        "ES",
        "FI",
        "FR",
        "GB",
        "GR",
        "HR",
        "HU",
        "IE",
        "IS",
        "IT",
        "LT",
        "LU",
        "LV",
        "MC",
        "MD",
        "ME",
        "MK",
        "MT",
        "NL",
        "NO",
        "PL",
        "PT",
        "RO",
        "RS",
        "SE",
        "SI",
        "SK",
        "UA",
        "UK",
        "austria",
        "belgium",
        "bulgaria",
        "switzerland",
        "cyprus",
        "czechia",
        "czech republic",
        "germany",
        "deutschland",
        "denmark",
        "estonia",
        "spain",
        "finland",
        "france",
        "united kingdom",
        "greece",
        "croatia",
        "hungary",
        "ireland",
        "iceland",
        "italy",
        "lithuania",
        "luxembourg",
        "latvia",
        "malta",
        "netherlands",
        "norway",
        "poland",
        "portugal",
        "romania",
        "serbia",
        "sweden",
        "slovenia",
        "slovakia",
        "ukraine",
        "europe",
        "eu",
        "emea",
    }
)
COUNTRY_NAMES: dict[str, str] = {
    "AT": "Austria",
    "AU": "Australia",
    "BE": "Belgium",
    "BR": "Brazil",
    "CA": "Canada",
    "CH": "Switzerland",
    "CN": "China",
    "CZ": "Czechia",
    "DE": "Germany",
    "DK": "Denmark",
    "EE": "Estonia",
    "ES": "Spain",
    "FI": "Finland",
    "FR": "France",
    "GB": "United Kingdom",
    "GR": "Greece",
    "HR": "Croatia",
    "HU": "Hungary",
    "IE": "Ireland",
    "IN": "India",
    "IT": "Italy",
    "JP": "Japan",
    "KR": "South Korea",
    "LT": "Lithuania",
    "LU": "Luxembourg",
    "LV": "Latvia",
    "MX": "Mexico",
    "NL": "Netherlands",
    "NO": "Norway",
    "NZ": "New Zealand",
    "PL": "Poland",
    "PT": "Portugal",
    "RO": "Romania",
    "SE": "Sweden",
    "SG": "Singapore",
    "SI": "Slovenia",
    "SK": "Slovakia",
    "TR": "Turkey",
    "UA": "Ukraine",
    "UK": "United Kingdom",
    "US": "USA",
}


def compact_places(places: list[str]) -> str:
    """Turn a list of places into a short, readable label (never 190 country codes)."""
    deduped = list(dict.fromkeys(p.strip() for p in places if p.strip()))
    if not deduped:
        return ""
    if len(deduped) >= 20:
        return "Worldwide"
    if len(deduped) > 3:
        in_eu = sum(1 for p in deduped if (p if len(p) == 2 else p.casefold()) in _EU_SET)
        if in_eu == len(deduped):
            return f"Europe ({len(deduped)} countries)"
        shown = [COUNTRY_NAMES.get(p, p) if len(p) == 2 and p.isupper() else p for p in deduped[:2]]
        return f"{', '.join(shown)} +{len(deduped) - 2} more"
    if all(len(p) == 2 and p.isupper() for p in deduped):
        return ", ".join(COUNTRY_NAMES.get(p, p) for p in deduped)
    return ", ".join(deduped)


def normalize_location_and_remote(
    raw_location: str | None, raw_remote: str | None
) -> tuple[str | None, str | None]:
    """Separate work mode ('remote'/'hybrid'/'onsite') from place ('City, Country' or 'Country')."""
    mode = raw_remote.strip().lower() if raw_remote and raw_remote.strip() else None
    if mode in ("on-site", "on site"):
        mode = "onsite"
    loc = (raw_location or "").strip()
    if not loc:
        return None, mode

    if mode is None:
        low = loc.casefold()
        if "remote" in low or "work from home" in low or "wfh" in low:
            mode = "remote"
        elif "hybrid" in low:
            mode = "hybrid"
        elif "on-site" in low or "onsite" in low or "on site" in low:
            mode = "onsite"

    cleaned = _MODE_TOKEN.sub(" ", loc)
    cleaned = re.sub(r"[\(\)\[\]]", " ", cleaned)
    parts = [
        re.sub(r"^[\s\-·/|,:;]+|[\s\-·/|,:;]+$", "", p) for p in re.split(r"[,;/|·]+", cleaned)
    ]
    kept = [re.sub(r"\s+", " ", p).strip() for p in parts if p]
    place = compact_places(kept)
    if not place:
        return None, mode
    if place.casefold() in _WORLDWIDE_ALIASES:
        return "Worldwide", mode or "remote"
    return place, mode


class SearchPreferencesStoreModel(TailrdModel):
    schema_version: int = 1
    active_name: str = "Default"
    profiles: list[SearchPreferences] = Field(default_factory=list)


class JobCandidate(TailrdModel):
    url: str
    title: str
    company: str
    location: str | None = None
    remote: str | None = None
    employment_type: str | None = None
    posted_date: date | None = None
    source: ResultSource = "web_search"
    description_text: str = ""
    source_attribution: str = ""


class VerifiedJob(TailrdModel):
    url: str
    company: str
    role_title: str
    location: str | None = None
    remote: str | None = None
    employment_type: str | None = None
    posted_date: date | None = None
    valid_through: date | None = None
    verification: VerificationStatus
    verification_note: str = ""
    source: ResultSource
    source_attribution: str = ""
    page_text: str = ""
    already_tracked_id: int | None = None

    @model_validator(mode="after")
    def _clean_place(self) -> VerifiedJob:
        clean_loc, clean_mode = normalize_location_and_remote(self.location, self.remote)
        object.__setattr__(self, "location", clean_loc)
        object.__setattr__(self, "remote", clean_mode)
        return self


class DroppedCandidate(TailrdModel):
    url: str
    title: str
    company: str
    reason: str


class SearchRun(TailrdModel):
    preference_name: str
    ran_at: datetime
    results: list[VerifiedJob] = Field(default_factory=list)
    unverified: list[VerifiedJob] = Field(default_factory=list)
    dropped: list[DroppedCandidate] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    sources_checked: list[str] = Field(default_factory=list)
