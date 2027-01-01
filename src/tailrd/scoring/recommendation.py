"""Apply recommendation: Strong Yes, Yes, Maybe or No, with reasons and hard blockers."""

from __future__ import annotations

import re
from collections.abc import Sequence
from datetime import date
from typing import Literal

from tailrd.gaps.detector import detect_gaps, profile_text
from tailrd.lang.names import LANG_ALIASES
from tailrd.models.jd import JobDescription
from tailrd.models.profile import Profile
from tailrd.scoring import constants as c
from tailrd.scoring.ats import LEVEL_NAMES, LEVELS, AtsDetail

Recommendation = Literal["Strong Yes", "Yes", "Maybe", "No"]
_MEANING = {
    "intern": "an internship or working-student role",
    "junior": "an entry-level role (up to about 2 years)",
    "mid": "a role for about 2 to 5 years of experience",
    "senior": "a role for 5 or more years of experience",
    "lead": "a role that leads a team or an area",
}
_CEFR = {"A1": 1, "A2": 2, "B1": 3, "B2": 4, "C1": 5, "C2": 6, "native": 7}
_NATIVE = {"native", "muttersprache", "muttersprachlich", "mother tongue"}
# An answer that says the requirement is not met.
_NO = re.compile(r"\s*(?:no|none|nope|nein|not|nicht|kein\w*)\b", re.IGNORECASE)
_PERSONAL = tuple(
    re.compile(p, re.IGNORECASE)
    for p in (
        r"driv\w+ licen[cs]e|führerschein|fahrerlaubnis",
        r"security clearance|sicherheitsüberprüfung",
        r"\bcitizen|staatsangehörig|staatsbürger",
        r"\btravel|reisebereitschaft|dienstreisen",
    )
)
_RELOCATE = re.compile(r"\brelocat|umzug", re.IGNORECASE)
_CERT_CODE = re.compile(r"\b[A-Za-z]{1,4}-?\d{2,4}\b")


def level_rank(level: str) -> int | None:
    """A language level as a number to compare: A1 is 1, native is 7."""
    low = level.strip().lower()
    if low in _NATIVE:
        return _CEFR["native"]
    m = re.search(r"\b([abc][12])\b", low)
    return _CEFR.get(m.group(1).upper()) if m else None


def find_blockers(profile: Profile, jd: JobDescription, answers: dict[str, str]) -> list[str]:
    """Must-have requirements the candidate cannot meet as far as the profile and answers show."""
    out: list[str] = []
    for req in jd.must_have:
        if req.kind == "permit":
            has = (
                profile.extras.work_authorization or profile.extras.eu_work_permit or ""
            ).strip() or any(k.startswith("permit:") for k in answers)
            if not has:
                out.append(f"Work authorization: {req.text}")
        elif req.kind == "language" and req.level:
            need = level_rank(req.level)
            for key, aliases in LANG_ALIASES.items():
                if not any(a in req.text.lower() for a in aliases):
                    continue
                mine = next((x for x in profile.languages if x.language.lower() in aliases), None)
                answered = answers.get(f"language:{key}")
                level = mine.level if mine else ""
                ranks = [
                    r for r in (level_rank(level), level_rank(answered) if answered else None) if r
                ]
                have = max(ranks) if ranks else None
                if need and (have is None or have < need):
                    shown = level or answered or "no level"
                    out.append(
                        f"{key.capitalize()} {req.level} required; your profile shows {shown}"
                    )
        elif req.kind == "cert":
            codes = _CERT_CODE.findall(req.text)
            held = (
                " ".join(x.name for x in profile.certifications).lower()
                + " "
                + " ".join(answers.values()).lower()
            )
            if codes and not any(code.lower() in held for code in codes):
                out.append(f"Certification: {req.text}")
    return out


def find_unconfirmed(
    profile: Profile, jd: JobDescription, answers: dict[str, str], today: date
) -> list[str]:
    """Must-have requirements about the person (permit, language, certificate, licence, clearance
    ...) that neither the profile nor an answer confirms. Skills are covered by the score."""
    yes = {k: v for k, v in answers.items() if v.strip() and not _NO.match(v)}
    open_reqs = [
        r
        for r in jd.must_have
        if r.kind in ("permit", "language", "cert")
        and detect_gaps(
            profile, jd.model_copy(update={"must_have": [r], "nice_to_have": []}), yes, set(), today
        )
    ]
    x = profile.extras
    known = "\n".join(
        [
            profile_text(profile), x.work_authorization or "", x.eu_work_permit or "",
            *(f"{key} {answer}" for key, answer in yes.items()),
        ]
    )  # fmt: skip
    for req in jd.must_have:
        if req in open_reqs:
            continue
        for pattern in _PERSONAL:
            if pattern.search(req.text) and not pattern.search(known):
                open_reqs.append(req)
                break
        else:
            if _RELOCATE.search(req.text) and not (x.relocation or _RELOCATE.search(known)):
                open_reqs.append(req)
    return list(dict.fromkeys(r.text for r in open_reqs))


def _steps_above(detail: AtsDetail, jd: JobDescription) -> int:
    """How many levels the job is above the experience. A junior job is never above it."""
    level = LEVELS.get(jd.seniority)
    if level is None or detail.level not in LEVEL_NAMES:
        return 0
    return max(0, level - max(1, LEVEL_NAMES.index(detail.level)))


def recommend(
    detail: AtsDetail, blockers: list[str], jd: JobDescription, unconfirmed: Sequence[str] = ()
) -> tuple[Recommendation, list[str]]:
    score, coverage = detail.report.score, detail.coverage
    above = _steps_above(detail, jd)
    short = detail.years < max((r.min_years or 0 for r in jd.must_have), default=0)
    if blockers and (len(blockers) >= 2 or score < c.YES_SCORE):
        label: Recommendation = "No"
    elif blockers or (above >= 2 and score >= c.MAYBE_SCORE):
        label = "Maybe"
    elif score >= c.STRONG_YES_SCORE and coverage >= c.STRONG_YES_COVERAGE:
        label = "Yes" if unconfirmed or above or short else "Strong Yes"
    elif score >= c.YES_SCORE and coverage >= c.YES_COVERAGE:
        label = "Yes"
    elif score >= c.MAYBE_SCORE:
        label = "Maybe"
    else:
        label = "No"
    return label, _reasons(detail, blockers, jd, unconfirmed)


def _fit_reason(detail: AtsDetail, jd: JobDescription, fit: int) -> str:
    level = LEVELS.get(jd.seniority)
    if level is None or detail.level not in LEVEL_NAMES:
        return f"Experience fit is {fit} of 20."
    gap = abs(level - LEVEL_NAMES.index(detail.level))
    close = (
        "The level of the job and your experience match."
        if gap == 0
        else f"The level of the job and your experience are {gap} step{'s' if gap > 1 else ''} apart; "
        "the further apart, the lower the score, whether you have more or less experience than the job asks for."
    )
    student = round(detail.years - detail.regular, 1)
    less = f" ({student:g} of them student jobs or thesis work)" if student > 0 else ""
    above = _steps_above(detail, jd)
    limit = (
        f" This keeps the result at {'Maybe' if above > 1 else 'Yes'} or lower." if above else ""
    )
    return (
        f"Experience and seniority fit is {fit} of 20. The job reads as {_MEANING[jd.seniority]}; "
        f"your profile shows about {detail.years:g} years{less}, which looks {detail.level}-level. "
        f"{close}{limit}"
    )


def _reasons(
    detail: AtsDetail, blockers: list[str], jd: JobDescription, unconfirmed: Sequence[str]
) -> list[str]:
    r = detail.report
    reasons: list[str] = []
    total = len(detail.terms)
    if total:
        reasons.append(
            f"{len(r.matched)} of {total} requested skills and keywords appear in your CV"
            + (f" (for example {', '.join(r.matched[:4])})." if r.matched else ".")
        )
    must_missing = [t.label for t in detail.terms if t.weight == 2 and t.label in r.missing]
    if must_missing:
        reasons.append(f"Required but not shown in your CV: {', '.join(must_missing[:5])}.")
    elif total:
        reasons.append("Every must-have skill the job lists is covered by your CV.")
    for b in blockers[:2]:
        reasons.append(f"Possible blocker: {b}.")
    if unconfirmed and not blockers:
        reasons.append(
            f"Not confirmed in your profile or answers: {'; '.join(unconfirmed[:3])}. "
            "Check this before you apply; it keeps the result below Strong Yes."
        )
    fit = r.breakdown["experience_fit"]
    reasons.append(_fit_reason(detail, jd, fit))
    reasons.extend([n for n in detail.notes if not n.startswith("Layout tip")][:1])
    while len(reasons) < 3:
        reasons.append(f"Overall ATS score is {r.score} of 100.")
    return reasons[:5]
