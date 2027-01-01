"""ATS score: deterministic, explainable, and honest about being an estimate."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from typing import Literal

from tailrd.gaps.detector import experience_years, profile_text, regular_years
from tailrd.generate.fitter import SPILL_LINES
from tailrd.lang.dates import has_foreign_date_format
from tailrd.lang.labels import labels
from tailrd.lang.names import LANG_ALIASES
from tailrd.models.analysis import AtsReport
from tailrd.models.documents import CvContent, Lang
from tailrd.models.jd import JobDescription, Requirement
from tailrd.models.profile import Profile
from tailrd.render.manifest import Manifest
from tailrd.render.pdf import PdfReport
from tailrd.skills import canonical_skill, find_skills, mentions, similar_hit
from tailrd.textutil import norm

W_KEYWORDS, W_STRUCTURE, W_FORMAT, W_FIT = 45, 20, 15, 20
_CERT_CODE = re.compile(r"\b[A-Za-z]{1,4}-?\d{2,4}\b")
LEVELS = {"intern": 0, "junior": 1, "mid": 2, "senior": 3, "lead": 4}
_TITLE_STOP = {"m/w/d", "w/m/d", "m/f/d", "the", "und", "and", "for", "bei", "als"}

TermKind = Literal["skill", "language", "cert", "keyword"]


@dataclass(frozen=True)
class Term:
    label: str
    weight: int  # 2 for must-have, 1 for nice-to-have and plain keywords
    kind: TermKind


def build_terms(jd: JobDescription) -> list[Term]:
    """What the job asks for, weighted: must-have counts double."""
    found: dict[str, Term] = {}

    def add(term: Term) -> None:
        key = term.label.casefold()
        if key not in found or found[key].weight < term.weight:
            found[key] = term

    def from_requirement(req: Requirement, weight: int) -> None:
        for skill in find_skills(req.text):
            add(Term(skill, weight, "skill"))
        if req.kind == "language":
            for key, aliases in LANG_ALIASES.items():
                if any(a in req.text.lower() for a in aliases):
                    add(Term(key.capitalize(), weight, "language"))
        if req.kind == "cert":
            for code in _CERT_CODE.findall(req.text):
                add(Term(code, weight, "cert"))

    for req in jd.must_have:
        from_requirement(req, 2)
    for req in jd.nice_to_have:
        from_requirement(req, 1)
    for keyword in jd.keywords:
        canon = canonical_skill(keyword)
        add(Term(canon or keyword, 1, "skill" if canon else "keyword"))
    return list(found.values())


def term_matches(term: Term, text: str) -> bool:
    if term.kind == "language":
        low = text.lower()
        return any(a in low for a in LANG_ALIASES.get(term.label.lower(), (term.label.lower(),)))
    if term.kind == "cert":
        return bool(re.search(re.escape(term.label), text, re.IGNORECASE))
    if term.kind == "skill":
        return mentions(text, term.label)
    return norm(term.label) in norm(text)


@dataclass(frozen=True)
class AtsInputs:
    profile: Profile
    jd: JobDescription
    cv: CvContent
    pdf: PdfReport
    manifest: Manifest
    lang: Lang
    today: date
    answers: dict[str, str] = field(default_factory=dict)  # the user's confirmed answers


@dataclass(frozen=True)
class AtsDetail:
    report: AtsReport
    coverage: float  # share of must-have weight that is matched
    notes: list[str]  # plain-language findings behind the score
    terms: list[Term]
    matched_terms: list[Term]
    covered: list[tuple[str, str]] = field(default_factory=list)  # (term, what in the profile)
    years: float = 0.0  # years of experience the profile shows
    regular: float = 0.0  # the same without student jobs, internships and thesis work
    level: str = ""  # what the experience looks like: entry, junior, mid, senior or lead


def evidence_text(inp: AtsInputs) -> str:
    """Everything the candidate has told Tailrd, not only what fits on this CV."""
    langs = " ".join(f"{x.language} {x.level}" for x in inp.profile.languages)
    return "\n".join([profile_text(inp.profile), langs, *inp.answers.values()])


def _keyword_points(
    inp: AtsInputs,
) -> tuple[int, list[Term], list[Term], float, list[tuple[str, str]]]:
    terms = build_terms(inp.jd)
    if not terms:
        return W_KEYWORDS, [], [], 1.0, []
    knowledge = evidence_text(inp)
    matched: list[Term] = []
    covered: list[tuple[str, str]] = []
    for t in terms:
        if term_matches(t, inp.pdf.text):
            matched.append(t)
        elif term_matches(t, knowledge):
            matched.append(t)
            covered.append((t.label, t.label))
        elif t.kind in ("skill", "keyword") and (hit := similar_hit(t.label, knowledge)):
            matched.append(t)
            covered.append((t.label, hit))
    total = sum(t.weight for t in terms)
    points = round(W_KEYWORDS * sum(t.weight for t in matched) / total)
    must_total = sum(t.weight for t in terms if t.weight == 2)
    must_hit = sum(t.weight for t in matched if t.weight == 2)
    return (
        points,
        matched,
        [t for t in terms if t not in matched],
        (must_hit / must_total if must_total else 1.0),
        covered,
    )


def _structure_points(inp: AtsInputs, notes: list[str]) -> int:
    lab = labels(inp.lang)
    text = inp.pdf.text
    low = text.casefold()  # headings in capitals (a layout choice) are the same headings
    points = 0.0
    c = inp.profile.contact
    if c.full_name and c.full_name.casefold() in low:
        points += 3
    else:
        notes.append("Your name is not found in the PDF text.")
    if c.email and c.email.casefold() in low:
        points += 2
    if c.phone and re.sub(r"\D", "", c.phone) in re.sub(r"\D", "", text):
        points += 1
    expected = [
        k
        for k, has in (
            ("experience", bool(inp.profile.experience)),
            ("education", bool(inp.profile.education)),
            ("skills", bool(inp.profile.skills)),
        )
        if has
    ]
    if not expected:
        points += 10
    else:
        per = 10 / len(expected)
        for key in expected:
            if lab[key].casefold() in low:
                points += per
            else:
                notes.append(f"The standard heading '{lab[key]}' is missing.")
    other = labels("en" if inp.lang == "de" else "de")
    foreign = [
        other[k]
        for k in ("experience", "education", "skills")
        if other[k].casefold() in low and other[k].casefold() != lab[k].casefold()
    ]
    if foreign:
        notes.append(f"Headings from the other language were found: {', '.join(foreign)}.")
    else:
        points += 4
    return round(min(points, W_STRUCTURE))


def _format_points(inp: AtsInputs, notes: list[str]) -> int:
    """Document hygiene: everything here is in Tailrd's hands, so a clean file scores in full."""
    points = 0
    if inp.pdf.text.strip():
        points += 5
    else:
        notes.append("The PDF has no selectable text.")
    if inp.pdf.all_fonts_embedded:
        points += 3
    else:
        notes.append("Some fonts are not embedded in the PDF.")
    if not has_foreign_date_format(inp.pdf.text, inp.lang):
        points += 3
    else:
        notes.append("Dates in two different formats were found.")
    spill = inp.pdf.pages > 1 and inp.pdf.last_page_lines <= SPILL_LINES
    if not spill:
        points += 3
    else:
        notes.append("The last page holds only a few lines.")
    if inp.pdf.pages > inp.cv.page_target:
        notes.append(
            f"The CV has {inp.pdf.pages} pages; about {inp.cv.page_target} is usual for this job. "
            "It does not change the score."
        )
    allowed_images = ("photo" in inp.manifest.images_allowed) + (
        "signature" in inp.manifest.images_allowed
    )
    if inp.pdf.images <= allowed_images:
        points += 1
    else:
        notes.append("The PDF holds more pictures than the layout allows.")
    if not inp.manifest.ats_safe:
        notes.append(
            "Layout tip: this layout uses columns or a table; for a strict application portal the "
            "ATS-Safe layout is the safest. It does not change the score."
        )
    return min(points, W_FORMAT)


LEVEL_NAMES = ["entry", "junior", "mid", "senior", "lead"]


def _level_of(years: float) -> int:
    return 0 if years < 1 else 1 if years < 2 else 2 if years < 5 else 3 if years < 9 else 4


def _have_level(years: float, regular: float) -> int:
    """Employers read student work as a start, so it counts up to junior level only."""
    return max(_level_of(regular), min(_level_of(years), 1))


def _title_words(title: str) -> set[str]:
    return {w for w in norm(title).split() if len(w) >= 4 and w not in _TITLE_STOP}


def _fit_points(inp: AtsInputs, matched: list[Term], terms: list[Term], notes: list[str]) -> int:
    points = 0.0
    need = max((r.min_years or 0 for r in inp.jd.must_have), default=0)
    have = experience_years(inp.profile.experience, inp.today)
    if need:
        points += min(1.0, have / need) * 10
        if have < need:
            notes.insert(0, f"The job asks for {need:g}+ years; your profile shows about {have:g}.")
    else:
        points += 7
    jd_level = LEVELS.get(inp.jd.seniority)
    have_level = _have_level(have, regular_years(inp.profile.experience, inp.today))
    if jd_level is None:
        points += 4
    else:
        gap = abs(jd_level - have_level)
        points += 6 if gap == 0 else 3 if gap == 1 else 0
        if gap >= 2:
            notes.append(
                f"The job looks {inp.jd.seniority}-level; your experience looks {LEVEL_NAMES[have_level]}-level."
            )
    recent = max(inp.profile.experience, key=lambda e: e.start.sort_key(), default=None)
    if recent is not None:
        overlap = _title_words(recent.title) & _title_words(inp.jd.role_title)
        recent_text = " ".join(
            [recent.title, *(b.text for b in recent.bullets), *recent.technologies]
        )
        hits = [t for t in terms if term_matches(t, recent_text)]
        points += 2 if overlap else 0
        points += 2 * (len(hits) / len(terms)) if terms else 2
    return round(min(points, W_FIT))


def score_ats(inp: AtsInputs) -> AtsDetail:
    notes: list[str] = []
    kw, matched, missing, coverage, covered = _keyword_points(inp)
    terms = [*matched, *missing]
    if covered:
        shown = "; ".join(t if t == w else f"{t} (as {w})" for t, w in covered[:6])
        notes.append(
            f"Your profile covers these job terms in other words or not on this CV: {shown}. "
            "They are not counted as missing."
        )
    structure = _structure_points(inp, notes)
    fmt = _format_points(inp, notes)
    fit = _fit_points(inp, matched, terms, notes)
    breakdown = {"keywords": kw, "structure": structure, "formatting": fmt, "experience_fit": fit}
    report = AtsReport(
        score=sum(breakdown.values()),
        breakdown=breakdown,
        matched=[t.label for t in matched],
        missing=[t.label for t in missing],
        covered=[t if t == w else f"{t} (as {w})" for t, w in covered],
    )
    years = experience_years(inp.profile.experience, inp.today)
    regular = regular_years(inp.profile.experience, inp.today)
    level = LEVEL_NAMES[_have_level(years, regular)]
    return AtsDetail(report, coverage, notes, terms, matched, covered, years, regular, level)
