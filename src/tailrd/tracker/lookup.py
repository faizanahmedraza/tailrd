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


def company_key(company: str) -> str:
    """A company name for comparing: no case, punctuation or legal form."""
    normalized = re.sub(r"[\W_]+", " ", company.casefold()).strip()
    tokens = [t for t in normalized.split() if t not in LEGAL_SUFFIXES]
    return " ".join(tokens) if tokens else normalized


def is_submitted(app: Application) -> bool:
    """Anything past a draft counts as applied (withdrawn and rejected included)."""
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


def _token_overlap(a: str, b: str) -> bool:
    ta, tb = a.split(), b.split()
    if not ta or not tb or ta == tb:
        return False
    short, long_ = (ta, tb) if len(ta) <= len(tb) else (tb, ta)
    n = len(short)
    return any(long_[i : i + n] == short for i in range(len(long_) - n + 1))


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
            elif _token_overlap(app_key, key):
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
