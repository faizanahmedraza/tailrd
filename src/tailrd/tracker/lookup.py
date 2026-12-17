"""Look up tracked applications by company, so agents can skip employers already applied to."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from tailrd.models.application import Application

# Legal-form tokens dropped before comparing company names ("Acme GmbH" == "ACME").
LEGAL_SUFFIXES = frozenset(
    {
        "gmbh", "mbh", "ag", "se", "kg", "kgaa", "ug", "ohg", "gbr", "ev", "co", "inc", "ltd",
        "limited", "llc", "corp", "corporation", "plc", "sarl", "sa", "bv", "nv", "ab", "as",
        "oy", "spa", "srl", "pte", "pty",
    }
)  # fmt: skip


# The shortest name that counts as similar to a longer one starting with it: "Sonar" and
# "SonarSource", but not "Meta" and "Metabase".
MIN_PREFIX = 5


def _company_tokens(company: str) -> list[str]:
    tokens = re.sub(r"[\W_]+", " ", company.casefold()).split()
    return [t for t in tokens if t not in LEGAL_SUFFIXES] or tokens


def company_key(company: str) -> str:
    """A company name for comparing: no case, spaces, punctuation or legal form, so "super.AI"
    and "SuperAI GmbH" are the same."""
    return "".join(_company_tokens(company))


def is_submitted(app: Application) -> bool:
    """Past a draft counts as applied, except a job withdrawn before it was ever sent."""
    if app.status == "withdrawn":
        return app.applied_on is not None or app.applied_at is not None
    return app.status != "draft"


@dataclass
class CompanyCheck:
    query: str
    key: str
    applications: list[Application] = field(default_factory=list)
    # Same words in a longer or shorter name ("Siemens" vs "Siemens Healthineers"): for review.
    similar: list[Application] = field(default_factory=list)

    @property
    def already_applied(self) -> bool:
        return any(is_submitted(a) for a in self.applications)

    @property
    def has_draft(self) -> bool:
        return any(a.status == "draft" for a in self.applications)


def _contains(tokens: list[str], part: list[str]) -> bool:
    n = len(part)
    return bool(part) and any(tokens[i : i + n] == part for i in range(len(tokens) - n + 1))


def _similar(a: str, b: str) -> bool:
    ta, tb = _company_tokens(a), _company_tokens(b)
    if _contains(ta, tb) or _contains(tb, ta):
        return True
    short, long_ = sorted((company_key(a), company_key(b)), key=len)
    return len(short) >= MIN_PREFIX and long_.startswith(short)


def named_in(apps: list[Application], text: str) -> list[Application]:
    """Applications whose company is named in a short text such as a job title line."""
    words = re.sub(r"[\W_]+", " ", text.casefold()).split()
    return [a for a in apps if _contains(words, _company_tokens(a.company))]


def check_companies(apps: list[Application], companies: list[str]) -> list[CompanyCheck]:
    """For each company name, the tracked applications at that company (newest first)."""
    keyed = [(company_key(a.company), a) for a in apps]
    results: list[CompanyCheck] = []
    for query in companies:
        if not query.strip():
            continue
        key = company_key(query)
        check = CompanyCheck(query=query.strip(), key=key)
        for app_key, app in keyed:
            if app_key == key:
                check.applications.append(app)
            elif _similar(app.company, query):
                check.similar.append(app)
        check.applications.sort(key=lambda a: a.id or 0, reverse=True)
        check.similar.sort(key=lambda a: a.id or 0, reverse=True)
        results.append(check)
    return results


@dataclass
class TrackedCompany:
    key: str
    names: list[str]
    statuses: list[str]
    applied: bool


def tracked_companies(apps: list[Application]) -> list[TrackedCompany]:
    """Every company in the tracker once, for building a search exclusion list."""
    grouped: dict[str, list[Application]] = {}
    for app in apps:
        grouped.setdefault(company_key(app.company), []).append(app)
    out: list[TrackedCompany] = []
    for key in sorted(grouped):
        group = grouped[key]
        out.append(
            TrackedCompany(
                key=key,
                names=sorted({a.company for a in group}),
                statuses=sorted({a.status for a in group}),
                applied=any(is_submitted(a) for a in group),
            )
        )
    return out
