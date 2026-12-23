"""Which tracked application an email is about: company, job reference and role words."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import timedelta
from functools import cached_property, lru_cache

from tailrd.mail.classify import strip_job_recommendations
from tailrd.mail.models import MailMessage
from tailrd.models.application import Application

# Words that do not identify a company on their own.
_LEGAL = {
    "gmbh", "mbh", "ag", "se", "kg", "kgaa", "ug", "ohg", "gbr", "ev", "co", "inc", "ltd", "llc",
    "plc", "corp", "corporation", "company", "sa", "sas", "bv", "nv", "ab", "oy", "srl", "spa",
    "the", "und", "and", "der", "die", "das", "group", "gruppe", "holding", "international",
    "deutschland", "germany", "europe", "gesellschaft",
}  # fmt: skip
_GENERIC = {
    "european", "global", "digital", "solutions", "systems", "software", "tech", "technology",
    "technologies", "consulting", "services", "service", "partners", "recruit", "recruiting",
    "talent", "personal", "people", "careers", "career", "jobs", "media", "data", "cloud",
    "health", "energy", "travel", "portal", "comparison", "bank", "insurance", "network", "labs",
    "studio", "develop", "developer", "development", "engineer", "engineering", "build", "design",
    "code", "work", "team", "hire", "hiring", "apply", "product", "platform", "project",
    "research", "science", "security", "robotics", "embedded", "mobile", "web", "app", "scale",
    "core", "open", "next", "focus", "impact", "smart", "craft", "linear",
    "machine", "learning", "reply", "artificial", "intelligence", "agentic", "analytics",
    "automation", "autonomous", "aerospace", "ai", "ml", "it", "io", "hq", "search", "hub",
    "mail", "email", "message", "hello", "welcome", "update", "status", "enterprise", "ventures",
    "capital", "finance", "financial", "logistics", "mobility", "commerce", "marketing",
    "payments", "management", "operations", "infrastructure", "electronics", "communications",
    "information", "computing", "computer", "interactive", "creative", "innovation", "innovations",
    "strategy", "strategic", "dynamics", "quantum", "cyber", "neural", "deep", "auto", "works",
    "factory", "agency", "institute", "academy", "foundation", "center", "centre",
}  # fmt: skip
_ROLE_STOP = {
    "senior", "junior", "lead", "staff", "principal", "head", "mid", "and", "und", "for", "der",
    "die", "das", "mit", "with", "the", "in", "im", "of", "m", "w", "d", "f", "x", "mwd", "wmd",
}  # fmt: skip
_WORD = re.compile(r"[a-z0-9äöüß]+")

MIN_SCORE = 3  # at least the company somewhere, or the job reference
# Applicant tracking systems send for many employers; their local part often names the company
# (siemens@myworkday.com), so it counts like the employer's own domain.
ATS_DOMAINS = (
    "greenhouse", "lever", "ashbyhq", "workday", "myworkday", "personio", "smartrecruiters",
    "recruitee", "teamtailor", "breezy", "icims", "workable", "join.com", "rippling", "hibob",
    "successfactors", "softgarden", "d-vinci", "prescreen", "taleo", "bamboohr", "jazzhr",
    "jobvite", "linkedin", "stepstone", "indeed", "xing", "wellfound",
)  # fmt: skip
_GENERIC_LOCAL = {"noreply", "no", "reply", "donotreply", "notifications", "notification", "jobs",
                  "careers", "career", "recruiting", "talent", "hr", "info", "mail", "team",
                  "hello", "support", "apply", "application", "applications", "bewerbung"}  # fmt: skip


def _words(text: str) -> list[str]:
    return _WORD.findall(text.casefold())


@lru_cache(maxsize=4096)
def _company_tokens(company: str) -> tuple[tuple[str, ...], bool]:
    words = [w for w in _words(company) if w not in _LEGAL and len(w) >= 2]
    specific = tuple(w for w in words if w not in _GENERIC)
    return (specific, True) if specific else (tuple(words), False)


def company_tokens(company: str) -> tuple[list[str], bool]:
    """The words that name the company ("Brose-Gruppe" -> ["brose"]), and whether they are
    distinctive. A name made only of common words must match as a whole."""
    tokens, distinctive = _company_tokens(company)
    return list(tokens), distinctive


def is_ats(domain: str) -> bool:
    return any(ats in domain for ats in ATS_DOMAINS)


def _is_ats_vendor(first: str) -> bool:
    """True for a tracked employer that itself runs a recruiting system, such as Ashby."""
    return len(first) >= 4 and any(ats.startswith(first) for ats in ATS_DOMAINS)


def _has_everyday_part(company: str) -> bool:
    """True when common words were left out of the name ("Future Electronics" -> "future")."""
    words = [w for w in _words(company) if w not in _LEGAL and len(w) >= 2]
    return len(words) > len(_company_tokens(company)[0])


_YEAR_ONLY = re.compile(r"^(?:19|20)\d{2}$")


def is_searchable_job_id(ref: str) -> bool:
    """True when a tracked job_id looks like a real ATS reference code, not a plain word or year."""
    cleaned = ref.strip()
    if len(cleaned) < 4 or cleaned.casefold().startswith("ref-"):
        return False
    if not any(ch.isdigit() for ch in cleaned):
        return False
    return _YEAR_ONLY.fullmatch(cleaned) is None


@lru_cache(maxsize=4096)
def _phrase_regex(tokens: tuple[str, ...]) -> re.Pattern[str]:
    sep = r"[\s\-_&/.]+"
    return re.compile(r"\b" + sep.join(re.escape(t) for t in tokens) + r"\b", re.IGNORECASE)


# Job boards give some names as one word ("planetlabs"), while the emails say "Planet".
_JOINED = re.compile(r"([a-zäöüß0-9]{4,}?)(labs?|ai|tech)")
_HIRING_WORDS = _GENERIC | _LEGAL | {"acquisition", "at", "from", "no"}


@lru_cache(maxsize=4096)
def _short_name_regex(short: str) -> re.Pattern[str]:
    """The short name where it can only be the employer ("interest in Planet"). It must be
    capitalised and not start a longer name, since it may be a common word ("together")."""
    cue = r"(?i:interest in|appl\w+ (?:to|at|with)|joining|working (?:at|for|with)|bewerbung bei|@)"
    name = f"(?:{re.escape(short.capitalize())}|{re.escape(short.upper())})"
    return re.compile(rf"{cue}\s+{name}\b(?!\s+[A-Z])")


def _joined_name_score(company: str, view: _View) -> tuple[int, str]:
    parts = _JOINED.fullmatch(company)
    if parts is None or parts[1] in _GENERIC:
        return 0, ""
    short = parts[1]
    if short in (view.domain, *view.local_words):
        return 5, "sender address"
    spaced = _phrase_regex((short, parts[2]))
    if view.name_words - _HIRING_WORDS == {short} or spaced.search(view.message.sender_name):
        return 4, "sender name"
    if spaced.search(view.text) or _short_name_regex(short).search(view.text):
        return 3, "email text"
    return 0, ""


class _View:
    """An email split into words once, however many applications it is compared with."""

    def __init__(self, message: MailMessage) -> None:
        self.message = message
        self.body = strip_job_recommendations(message.body)
        self.text = f"{message.subject}\n{self.body}"
        self.domain = re.sub(r"[^a-z0-9]", "", message.sender_domain.rsplit(".", 1)[0])
        local = message.sender_address.partition("@")[0].casefold()
        self.local_words = (
            {w for w in _words(local) if w not in _GENERIC_LOCAL}
            if is_ats(message.sender_domain)
            else set()
        )

    @cached_property
    def name_words(self) -> set[str]:
        return set(_words(self.message.sender_name))

    @cached_property
    def subject_words(self) -> set[str]:
        return set(_words(self.message.subject))

    @cached_property
    def text_words(self) -> set[str]:
        return set(_words(self.text))


@dataclass
class Match:
    app: Application
    score: int
    reasons: list[str] = field(default_factory=list)

    @property
    def job_fits(self) -> bool:
        """The email fits the job itself (title or reference), not just the company."""
        return any(r in ("role", "role in subject", "job reference") for r in self.reasons)


def _company_score(app: Application, view: _View) -> tuple[int, str]:
    tokens, distinctive = _company_tokens(app.company)
    if not tokens:
        return 0, ""
    first = tokens[0]
    joined_company = "".join(tokens)
    domain = view.domain
    if is_ats(view.message.sender_domain) and _is_ats_vendor(first):
        # Every employer's mail from ashbyhq.com names Ashby in the address and the footer.
        named = first in view.name_words or first in view.subject_words
        return (4, "sender name or subject") if named else (0, "")
    if len(joined_company) >= 4 and joined_company == domain:
        return 5, "sender address"
    if (distinctive or len(tokens) == 1) and first == domain:
        return 5, "sender address"
    # "Trust In SODA" is not trustpilot.com: a longer name needs more than its first word there.
    rest = domain.replace(first, "", 1)
    known = {*_words(app.company)[1:], *_LEGAL, *_GENERIC}
    if (
        distinctive
        and len(first) >= 4
        and first in domain
        and (len(tokens) == 1 or any(rest.startswith(w) for w in known if len(w) >= 4))
    ):
        return 5, "sender address"
    if distinctive and (first in view.local_words or joined_company in view.local_words):
        return 5, "sender address"
    if len(tokens) == 1:
        if first in view.name_words:
            return 4, "sender name"
        # Single common English/German words (e.g. a company literally named "develop") must match
        # the sender, never casual words inside another company's email body or subject.
        if not distinctive:
            return 0, ""
        if first in view.subject_words:
            return 4, "subject"
        if first in view.text_words:
            # "Best wishes for the future" does not name Future Electronics.
            if _has_everyday_part(app.company) and not re.search(
                rf"\b(?:{re.escape(first.capitalize())}|{re.escape(first.upper())})\b", view.text
            ):
                return 0, ""
            # A distinctive company name as an exact whole word in the body (common for ATS portals
            # like JOIN, LinkedIn, Ashby, Greenhouse) is strong enough on its own, while still
            # ranking below a sender or subject match for another company.
            return 3, "email text"
        return _joined_name_score(first, view)
    # Multi-word company names: match the contiguous phrase (or joined form) so scattered common
    # words ("Machine Learning ... please do not reply") never false-match "Machine Learning Reply".
    phrase = _phrase_regex(tokens)
    if phrase.search(view.message.sender_name) or (
        distinctive and all(t in view.name_words for t in tokens)
    ):
        return 4, "sender name"
    if phrase.search(view.message.subject) or joined_company in view.subject_words:
        return 4, "subject"
    if phrase.search(view.text) or joined_company in view.text_words:
        return (3, "email text") if (distinctive or len(tokens) >= 3) else (2, "email text")
    return 0, ""


@lru_cache(maxsize=4096)
def _role_words(role: str) -> tuple[str, ...]:
    return tuple(w for w in _words(role) if w not in _ROLE_STOP and len(w) >= 3)


def _role_score(app: Application, text_words: set[str]) -> int:
    role_words = _role_words(app.role)
    if not role_words:
        return 0
    hits = sum(1 for w in role_words if w in text_words)
    share = hits / len(role_words)
    # Every word of a multi-word role named in the email beats a partial overlap, so
    # "DevOps Engineer - Linux & Robotics" wins over "Software Engineer Robotics" at one company.
    if share == 1 and len(role_words) >= 2:
        return 3
    return 2 if share >= 0.6 else 1 if share >= 0.3 else 0


def _job_id_hit(app: Application, subject_body: str) -> bool:
    ref = app.job_id.strip()
    if not is_searchable_job_id(ref):
        return False
    return (
        re.search(rf"(?<![\w-]){re.escape(ref)}(?![\w-])", subject_body, re.IGNORECASE) is not None
    )


def _score(app: Application, view: _View) -> Match:
    points, reasons = 0, []
    company, where = _company_score(app, view)
    if company:
        points += company
        reasons.append(f"company in {where}")
    if _job_id_hit(app, view.text):
        points += 5
        reasons.append("job reference")
    if points:
        role = _role_score(app, view.text_words)
        if role:
            points += role
            # One shared word ("software") does not show that it is this job.
            reasons.append("role" if role >= 2 else "part of the role")
    return Match(app, points, reasons)


def score(app: Application, message: MailMessage) -> Match:
    return _score(app, _View(message))


MIN_ROLE_WORDS = 3  # a role-only match needs a specific title, not "Software Engineer"


_NAMES_EMPLOYER = re.compile(r"\b(?:at|bei)\s+[A-Z0-9]")


def _role_only_match(apps: list[Application], view: _View) -> tuple[Match | None, list[int]]:
    """Job boards like Indeed confirm with the job title alone ("Indeed Application: Full-Stack
    Developer, HandOS Platform"). When a job board or recruiting system sends a subject that holds
    every word of one tracked role, that role is the match; several equally specific roles stay
    ambiguous so the reply waits for review."""
    if not is_ats(view.message.sender_domain):
        return None, []
    if _NAMES_EMPLOYER.search(view.message.subject):
        return None, []  # "Your application to ... at Okta" is about Okta, which is not tracked
    subject = view.subject_words
    found = [
        (len(words), a)
        for a in apps
        if len(words := _role_words(a.role)) >= MIN_ROLE_WORDS and all(w in subject for w in words)
    ]
    if not found:
        return None, []
    longest = max(n for n, _ in found)
    best_apps = sorted((a for n, a in found if n == longest), key=lambda a: a.id or 0)
    best = Match(best_apps[-1], MIN_SCORE, ["role in subject"])
    return best, [a.id for a in best_apps[:-1] if a.id is not None]


def best_match(apps: list[Application], message: MailMessage) -> tuple[Match | None, list[int]]:
    """The application the email is most likely about, and others it could equally be about."""
    view = _View(message)
    if message.received is not None:
        # A reply cannot come before the application; one day of slack for time zones and for
        # applications entered the day after.
        latest = message.received.date() + timedelta(days=1)
        apps = [a for a in apps if a.applied_on is None or a.applied_on <= latest]
    matches = [m for m in (_score(a, view) for a in apps) if m.score >= MIN_SCORE]
    if not matches:
        return _role_only_match(apps, view)
    matches.sort(
        key=lambda m: (m.score, m.app.applied_on or m.app.created_at.date(), m.app.id or 0)
    )
    best = matches[-1]
    also = [m.app.id for m in matches[:-1] if m.score == best.score and m.app.id is not None]
    return best, also
