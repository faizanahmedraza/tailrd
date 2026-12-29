"""Find weak spots in a profile: missing numbers, skills without proof, outdated facts and saved
answers that disagree with it."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Literal

from tailrd.gaps.detector import experience_years, profile_text
from tailrd.models.profile import AnswerRecord, Profile
from tailrd.profile.dateparse import DATE_RE, parse_partial_date
from tailrd.skills import canonical_skill, find_skills, mentions, similar_hit

Kind = Literal["number", "skill", "outdated", "conflict"]
KIND_LABELS: dict[Kind, str] = {
    "number": "Missing numbers",
    "skill": "Skills with no supporting experience",
    "outdated": "Outdated facts",
    "conflict": "Facts that disagree with each other",
}
PERMIT_WARNING = timedelta(days=90)
REVIEW_AFTER = timedelta(days=180)
STUDY_YEARS = 6
_YEAR = re.compile(r"\b(?:19|20)\d{2}\b")
_YEARS_CLAIM = re.compile(r"(\d{1,2})\s*\+?\s*(?:years?|jahren?)\b", re.IGNORECASE)


@dataclass(frozen=True)
class Finding:
    kind: Kind
    text: str


def _has_number(text: str) -> bool:
    return bool(re.search(r"\d", _YEAR.sub("", text)))


def _numbers(profile: Profile) -> list[Finding]:
    found = []
    for job in profile.experience:
        where = f"{job.title} at {job.company}"
        if not job.bullets:
            found.append(Finding("number", f"{where}: no bullet points at all."))
        elif not any(_has_number(b.full_text) for b in job.bullets):
            found.append(
                Finding("number", f"{where}: no bullet shows a number (time, users, money, size).")
            )
    return found


def _unproven_skills(profile: Profile) -> list[Finding]:
    """Skills named in no job, project, education or certificate. The summary is no proof."""
    proof = profile_text(profile.model_copy(update={"skills": [], "summary": None}))

    def shown(name: str) -> bool:
        # "AWS (EC2, S3)" is backed when one of its parts is.
        parts = [p.strip() for p in re.split(r"[(),;/]", name) if len(p.strip()) >= 2]
        terms = [name, *parts, *find_skills(name)]
        return any(mentions(proof, t) or similar_hit(t, proof) for t in terms)

    names = [s.name for s in profile.skills if s.name.strip() and not shown(s.name)]
    if not names:
        return []
    return [Finding("skill", f"{', '.join(names)}: add where you used them, or remove them.")]


def _outdated(profile: Profile, today: date) -> list[Finding]:
    texts: list[str] = []
    x = profile.extras
    if x.permit_expires_on is not None and x.permit_expires_on <= today + PERMIT_WARNING:
        word = "ended" if x.permit_expires_on < today else "ends"
        texts.append(f"Your work permit {word} on {x.permit_expires_on.isoformat()}.")
    if x.earliest_start and (m := DATE_RE.search(x.earliest_start)):
        start = parse_partial_date(m.group())
        if start and (start.year, start.month or 12) < (today.year, today.month):
            texts.append(f"Your earliest start ({x.earliest_start}) is in the past.")
    running = [j for j in profile.experience if j.end is None]
    if running:
        newest = max(running, key=lambda j: j.start.sort_key())
        texts += [
            f"{j.title} at {j.company} is still marked as current, but you started at "
            f"{newest.company} later."
            for j in running
            if j is not newest
        ]
    for e in profile.education:
        if e.end is None and e.start is not None and today.year - e.start.year > STUDY_YEARS:
            texts.append(f"{e.degree} at {e.institution} has no end date.")
    years = experience_years(profile.experience, today)
    if (m := _YEARS_CLAIM.search(profile.summary or "")) and int(m.group(1)) + 1 <= years:
        texts.append(
            f'Your summary says "{m.group()}", but your jobs add up to about {years:g} years.'
        )
    if today - profile.updated_at.date() > REVIEW_AFTER:
        texts.append(f"Nothing was changed since {profile.updated_at.date().isoformat()}.")
    return [Finding("outdated", t) for t in texts]


_LEVEL = re.compile(r"\b[ABC][12]\b")
_SENIOR_TITLE = re.compile(
    r"\b(?:Senior|Lead|Principal|Staff)\s+(?:[A-Z][\w-]*\s+){0,2}"
    r"(?:Engineer|Developer|Architect|Scientist|Entwickler(?:in)?)\b"
)


def _answer_years(answer: str) -> float | None:
    """The one number of years an answer gives; None when it gives none or several."""
    if answer.strip().isdigit():
        return float(answer)
    claims = {float(n) for n in _YEARS_CLAIM.findall(answer)}
    return claims.pop() if len(claims) == 1 else None


def _conflicts(profile: Profile, answers: Sequence[AnswerRecord]) -> list[Finding]:
    texts: list[str] = []
    years: dict[str, list[tuple[float, str]]] = {}
    levels = {x.language.casefold(): x.level for x in profile.languages}
    # Numbered as in `tailrd profile summary`, so the user can find the answer.
    for i, record in enumerate(answers, 1):
        where, answer = f"saved answer ans-{i}", record.answer or ""
        kind, _, about = record.question_key.partition(":")
        if kind in ("tool", "years"):
            skills = find_skills(record.question)
            count = _answer_years(answer)
            if len(skills) == 1 and count is not None:
                years.setdefault(skills[0], []).append((count, where))
        elif kind == "language":
            said = "/".join(dict.fromkeys(_LEVEL.findall(answer)))
            mine = "/".join(dict.fromkeys(_LEVEL.findall(levels.get(about, ""))))
            if said and mine and said != mine:
                texts.append(
                    f"{about.capitalize()}: {where} says {said}, your profile says {mine}."
                )
    for skill, claims in years.items():
        own = next(
            (s.years for s in profile.skills if canonical_skill(s.name.split("(")[0]) == skill),
            None,
        )
        found = [*claims, *([(own, "your skills list")] if own is not None else [])]
        if len({n for n, _ in found}) > 1:
            said = ", ".join(f"{where} says {n:g} years" for n, where in found)
            texts.append(f"{skill}: {said}.")
    titles = " | ".join(j.title for j in profile.experience).casefold()
    sources = [(profile.summary or "", "your summary")]
    sources += [(r.answer or "", f"saved answer ans-{i}") for i, r in enumerate(answers, 1)]
    for text, where in sources:
        for title in dict.fromkeys(_SENIOR_TITLE.findall(text)):
            if title.casefold() not in titles:
                texts.append(f'Job title: {where} says "{title}", but no job in your CV has it.')
    return [Finding("conflict", t) for t in texts]


def check_profile(
    profile: Profile, today: date, answers: Sequence[AnswerRecord] = ()
) -> list[Finding]:
    """answers: the saved ones, in the order of AnswersLog.answered_records(only_saved=True)."""
    return [
        *_numbers(profile),
        *_unproven_skills(profile),
        *_outdated(profile, today),
        *_conflicts(profile, answers),
    ]
