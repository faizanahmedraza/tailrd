"""Compare a job's requirements with the profile and find what to ask the user."""

from __future__ import annotations

import re
from collections.abc import Iterable
from datetime import date

from tailrd.lang.names import LANG_ALIASES
from tailrd.models.gaps import Gap, Question
from tailrd.models.jd import JobDescription, Requirement
from tailrd.models.profile import Experience, LanguageSkill, Profile
from tailrd.skills import find_skills, mentions
from tailrd.textutil import norm

MAX_QUESTIONS = 8
MAX_NICE = 3
MAX_METRIC = 2
_OR = re.compile(r"\b(?:or|oder|/)\b", re.IGNORECASE)
_CEFR_ORDER = {"A1": 1, "A2": 2, "B1": 3, "B2": 4, "C1": 5, "C2": 6, "native": 7}
_NATIVE = {"native", "muttersprache", "muttersprachler", "mother tongue", "muttersprachlich"}
_STOP = {
    "experience", "erfahrung", "background", "kenntnisse", "knowledge", "good", "strong", "gute",
    "sehr", "with", "mit", "und", "oder", "the", "and", "for", "von", "der", "die", "das", "eine",
    "ein", "in", "im", "of", "a", "an", "to", "or", "branche", "bereich", "field",
}  # fmt: skip


def experience_years(jobs: Iterable[Experience], today: date) -> float:
    """Total years of work, with overlapping jobs counted once."""
    spans = sorted(
        (
            j.start.year * 12 + (j.start.month or 1),
            (j.end.year * 12 + (j.end.month or 12)) if j.end else today.year * 12 + today.month,
        )
        for j in jobs
    )
    total, cur_start, cur_end = 0, None, None
    for s, e in spans:
        if cur_end is None or s > cur_end + 1:
            if cur_start is not None and cur_end is not None:
                total += cur_end - cur_start + 1
            cur_start, cur_end = s, e
        else:
            cur_end = max(cur_end, e)
    if cur_start is not None and cur_end is not None:
        total += cur_end - cur_start + 1
    return round(total / 12, 1)


# shortcut: the profile has no job type, so only the title tells; add a field if titles miss too many.
_STUDENT_JOB = re.compile(
    r"\b(?:intern(?:ship)?|praktik\w+|werkstudent\w*|working student|student (?:assistant|worker)|"
    r"studentische\w*|hiwi|thesis (?:candidate|student|project)|"
    r"(?:master|bachelor|diploma)(?:['’]?s)? thesis|(?:master|bachelor|diplom|abschluss)arbeit)\b",
    re.IGNORECASE,
)


def regular_years(jobs: Iterable[Experience], today: date) -> float:
    """Years of work without student jobs, internships and thesis work."""
    return experience_years((j for j in jobs if not _STUDENT_JOB.search(j.title)), today)


def _skill_years(profile: Profile, skill: str, today: date) -> float:
    jobs = [
        j
        for j in profile.experience
        if mentions(" ".join([j.title, *(b.text for b in j.bullets), *j.technologies]), skill)
    ]
    years = experience_years(jobs, today)
    listed = next((s.years for s in profile.skills if mentions(s.name, skill) and s.years), None)
    return max(years, listed or 0.0)


def profile_text(profile: Profile) -> str:
    parts = [profile.summary or ""]
    parts += [s.name for s in profile.skills]
    for j in profile.experience:
        parts += [j.title, j.company, *(b.text for b in j.bullets), *j.technologies]
    for p in profile.projects:
        parts += [p.name, p.description, *p.technologies, *(b.text for b in p.bullets)]
    for e in profile.education:
        parts += [e.degree, e.field or "", e.institution, *e.notes]
    parts += [c.name for c in profile.certifications]
    parts += profile.interests
    return "\n".join(parts)


def _lang_in_text(text: str) -> list[str]:
    lowered = text.lower()
    return [k for k, aliases in LANG_ALIASES.items() if any(a in lowered for a in aliases)]


def _profile_language(profile: Profile, key: str) -> LanguageSkill | None:
    for lang in profile.languages:
        if lang.language.lower() in LANG_ALIASES[key]:
            return lang
    return None


def _level_rank(level: str) -> int | None:
    lowered = level.strip().lower()
    if lowered in _NATIVE:
        return _CEFR_ORDER["native"]
    m = re.search(r"\b([abc][12])\b", lowered)
    return _CEFR_ORDER.get(m.group(1).upper()) if m else None


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:40] or "item"


def _gap(
    req: Requirement | None,
    reason: str,
    key: str,
    text: str,
    kind: str = "text",
    required: bool = True,
) -> Gap:
    return Gap(
        requirement=req,
        reason=reason,
        question=Question(key=key, text=text, kind=kind),
        required=required,
    )


def _tool_gap(req: Requirement, text: str, profile: Profile, required: bool) -> Gap | None:
    skills = find_skills(req.text)
    if not skills:
        return None
    covered = [s for s in skills if mentions(text, s)]
    any_of = bool(_OR.search(req.text))
    if (any_of and covered) or len(covered) == len(skills):
        return None
    missing = [s for s in skills if s not in covered]
    names = " / ".join(missing)
    return _gap(
        req, "missing", f"tool:{_slug(names)}",
        f"The job asks for {names}. Have you used {'it' if len(missing) == 1 else 'any of these'}? "
        "If yes: where, and for how long?",
        required=required,
    )  # fmt: skip


def _years_gap(
    req: Requirement, text: str, profile: Profile, today: date, required: bool
) -> Gap | None:
    need = req.min_years or 0
    skills = find_skills(req.text)
    if skills:
        skill = skills[0]
        if not mentions(text, skill):
            return _gap(
                req, "missing", f"years:{_slug(skill)}",
                f"The job asks for {need:g}+ years with {skill}. Have you worked with {skill}? "
                "If yes: for how many years?",
                required=required,
            )  # fmt: skip
        have = _skill_years(profile, skill, today)
        if have >= need:
            return None
        return _gap(
            req, "years_unknown", f"years:{_slug(skill)}",
            f"The job asks for {need:g}+ years with {skill}. Your profile shows about {have:g}. "
            f"How many years have you really used {skill}?",
            "number", required,
        )  # fmt: skip
    total = experience_years(profile.experience, today)
    if total >= need:
        return None
    return _gap(
        req, "years_unknown", f"years:total-{need:g}",
        f"The job asks for {need:g}+ years of experience. Your profile shows about {total:g}. "
        "Do you have more relevant experience (jobs, freelance, internships) that is not listed?",
        required=required,
    )  # fmt: skip


def _language_gaps(req: Requirement, profile: Profile, required: bool) -> list[Gap]:
    gaps = []
    for key in _lang_in_text(req.text):
        label = key.capitalize()
        have = _profile_language(profile, key)
        qkey = f"language:{key}"
        if have is None:
            gaps.append(
                _gap(req, "missing", qkey, f"Do you speak {label}? Which level (A1 to C2, or native)?",
                     "level", required)
            )  # fmt: skip
        elif not have.level.strip():
            gaps.append(
                _gap(req, "level_unknown", qkey, f"Which level is your {label} (A1 to C2, or native)?",
                     "level", required)
            )  # fmt: skip
        elif (
            req.level
            and (need := _level_rank(req.level))
            and (got := _level_rank(have.level))
            and got < need
        ):
            gaps.append(
                _gap(req, "ambiguous", qkey,
                     f"The job asks for {label} at {req.level}. Your profile says {have.level}. "
                     "Is your level higher?", "level", required)
            )  # fmt: skip
    return gaps


def _cert_gap(req: Requirement, text: str, profile: Profile, required: bool) -> Gap | None:
    codes = re.findall(r"\b[A-Za-z]{1,4}-?\d{2,4}\b", req.text)
    names = [c.name for c in profile.certifications]
    hay = " ".join([*names, text])
    if any(mentions(hay, c) for c in codes):
        return None
    skills = find_skills(req.text)
    if skills and any(mentions(" ".join(names), s) for s in skills):
        return None
    if not codes and not skills and names:
        return None  # generic "certification" asked and the profile has one
    return _gap(
        req, "missing", f"cert:{_slug(req.text)}",
        f"The job mentions: \"{req.text}\". Do you hold this or a similar certification? "
        "If yes: name and year. If you are working on it, say so.",
        required=required,
    )  # fmt: skip


def _domain_gap(req: Requirement, text: str, required: bool) -> Gap | None:
    words = [w for w in norm(req.text).split() if len(w) >= 4 and w not in _STOP]
    text_norm = norm(text)
    if not words or any(w in text_norm or (len(w) >= 8 and w[:7] in text_norm) for w in words):
        return None
    return _gap(
        req, "ambiguous", f"domain:{_slug(req.text)}",
        f"The job mentions: \"{req.text}\". Do you have experience in this area? If yes: where and what?",
        required=required,
    )  # fmt: skip


def _permit_gap(req: Requirement, profile: Profile, required: bool) -> Gap | None:
    if (profile.extras.work_authorization or profile.extras.eu_work_permit or "").strip():
        return None
    return _gap(
        req, "missing", "permit:work_authorization",
        f"The job says: \"{req.text}\". What is your work authorization for this country "
        "(for example citizen, EU Blue Card, work visa)?",
        required=required,
    )  # fmt: skip


def _metric_gaps(profile: Profile) -> list[Gap]:
    recent = sorted(profile.experience, key=lambda j: j.start.sort_key(), reverse=True)[:MAX_METRIC]
    gaps = []
    for job in recent:
        if job.bullets and not any(re.search(r"\d", b.full_text) for b in job.bullets):
            gaps.append(
                _gap(None, "metric_missing", f"metric:{job.id}",
                     f"At {job.company} ({job.title}): can you give one number for your impact "
                     "(for example hours saved, users, revenue, error rate, team size)?",
                     required=False)
            )  # fmt: skip
    return gaps


def detect_gaps(
    profile: Profile,
    jd: JobDescription,
    answers: dict[str, str],
    known_gaps: set[str],
    today: date,
) -> list[Gap]:
    """Questions worth asking, most important first. Answered and skipped keys are never repeated."""
    text = "\n".join([profile_text(profile), *answers.values()])
    found: list[Gap] = []

    def collect(reqs: list[Requirement], required: bool) -> None:
        for req in reqs:
            if req.kind == "tool":
                result: list[Gap | None] = [_tool_gap(req, text, profile, required)]
            elif req.kind == "years":
                result = [_years_gap(req, text, profile, today, required)]
            elif req.kind == "language":
                result = list(_language_gaps(req, profile, required))
            elif req.kind == "cert":
                result = [_cert_gap(req, text, profile, required)]
            elif req.kind == "permit":
                result = [_permit_gap(req, profile, required)]
            elif req.kind == "domain":
                result = [_domain_gap(req, text, required)]
            else:
                result = []
            found.extend(g for g in result if g is not None)

    collect(jd.must_have, True)
    collect(jd.nice_to_have, False)
    found.extend(_metric_gaps(profile))

    seen: set[str] = set()
    ordered: list[Gap] = []
    nice = 0
    for gap in sorted(found, key=lambda g: (not g.required, g.reason == "metric_missing")):
        key = gap.question.key
        if key in seen or key in answers or key in known_gaps:
            continue
        if gap.requirement is not None and not gap.required:
            nice += 1
            if nice > MAX_NICE:
                continue
        seen.add(key)
        ordered.append(gap)
    return ordered[:MAX_QUESTIONS]
