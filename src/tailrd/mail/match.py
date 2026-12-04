"""Which tracked application an email is about: company, job reference and role words."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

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
    "technologies", "consulting", "services", "partners", "recruit", "recruiting", "talent",
    "personal", "people", "careers", "jobs", "media", "data", "cloud", "health", "energy",
    "travel", "portal", "comparison", "bank", "insurance", "network", "labs", "studio",
}  # fmt: skip
_ROLE_STOP = {
    "senior", "junior", "lead", "staff", "principal", "head", "mid", "and", "und", "for", "der",
    "die", "das", "mit", "with", "the", "in", "im", "of", "m", "w", "d", "f", "x", "mwd", "wmd",
}  # fmt: skip
_WORD = re.compile(r"[a-z0-9äöüß]+")

MIN_SCORE = 3  # at least the company somewhere, or the job reference


def _words(text: str) -> list[str]:
    return _WORD.findall(text.casefold())


def company_tokens(company: str) -> tuple[list[str], bool]:
    """The words that name the company ("Brose-Gruppe" -> ["brose"]), and whether they are
    distinctive. A name made only of common words must match as a whole."""
    words = [w for w in _words(company) if w not in _LEGAL and len(w) >= 2]
    specific = [w for w in words if w not in _GENERIC]
    return (specific, True) if specific else (words, False)


def _has_word(text_words: set[str], joined: str, token: str) -> bool:
    return token in text_words or (len(token) >= 5 and token in joined)


@dataclass
class Match:
    app: Application
    score: int
    reasons: list[str] = field(default_factory=list)


def _company_score(app: Application, message: MailMessage, subject_body: str) -> tuple[int, str]:
    tokens, distinctive = company_tokens(app.company)
    if not tokens:
        return 0, ""
    needed = tokens[:1] if distinctive else tokens
    first = tokens[0]
    domain = re.sub(r"[^a-z0-9]", "", message.sender_domain.rsplit(".", 1)[0])
    if distinctive and (first == domain or (len(first) >= 4 and first in domain)):
        return 4, "sender address"
    name_words = set(_words(message.sender_name))
    if all(t in name_words for t in needed):
        return 3, "sender name"
    text_words = set(_words(subject_body))
    joined = " ".join(_words(subject_body))
    if all(_has_word(text_words, joined, t) for t in needed):
        in_subject = first in set(_words(message.subject))
        return (3, "subject") if in_subject else (2, "email text")
    return 0, ""


def _role_score(app: Application, subject_body: str) -> int:
    role_words = [w for w in _words(app.role) if w not in _ROLE_STOP and len(w) >= 3]
    if not role_words:
        return 0
    text_words = set(_words(subject_body))
    share = sum(1 for w in role_words if w in text_words) / len(role_words)
    return 2 if share >= 0.6 else 1 if share >= 0.3 else 0


def _job_id_hit(app: Application, subject_body: str) -> bool:
    ref = app.job_id.strip()
    if len(ref) < 4 or ref.casefold().startswith("ref-"):  # generated slugs are not in emails
        return False
    return (
        re.search(rf"(?<![\w-]){re.escape(ref)}(?![\w-])", subject_body, re.IGNORECASE) is not None
    )


def score(app: Application, message: MailMessage) -> Match:
    text = f"{message.subject}\n{message.body}"
    points, reasons = 0, []
    company, where = _company_score(app, message, text)
    if company:
        points += company
        reasons.append(f"company in {where}")
    if _job_id_hit(app, text):
        points += 5
        reasons.append("job reference")
    if company or points:
        role = _role_score(app, text)
        if role:
            points += role
            reasons.append("role")
    return Match(app, points, reasons)


def best_match(apps: list[Application], message: MailMessage) -> tuple[Match | None, list[int]]:
    """The application the email is most likely about, and others it could equally be about."""
    matches = [m for m in (score(a, message) for a in apps) if m.score >= MIN_SCORE]
    if not matches:
        return None, []
    matches.sort(
        key=lambda m: (m.score, m.app.applied_on or m.app.created_at.date(), m.app.id or 0)
    )
    best = matches[-1]
    also = [m.app.id for m in matches[:-1] if m.score == best.score and m.app.id is not None]
    return best, also
