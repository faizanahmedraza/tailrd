"""Tailored CV: the model selects and rewords facts, code assembles the document and a verifier
checks every generated line against the candidate's facts."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
from typing import Literal

from pydantic import Field

from tailrd.errors import (
    ConfigError,
    LlmSchemaError,
    LlmUnavailableError,
    VerificationError,
)
from tailrd.gaps.detector import experience_years
from tailrd.generate.humanizer import Flag, posting_phrases, scan_cv
from tailrd.generate.verifier import Issue, verify_cv
from tailrd.lang.labels import labels, level_label
from tailrd.lang.names import language_label
from tailrd.lang.places import localize_place
from tailrd.llm.base import LlmClient, LlmRequest
from tailrd.llm.payload import Ledger, build_ledger
from tailrd.llm.prompt_loader import load_prompt
from tailrd.logging_setup import get_logger
from tailrd.models.base import TailrdModel
from tailrd.models.documents import CvContent, CvItem, CvSection, Lang
from tailrd.models.jd import JobDescription
from tailrd.models.profile import Experience, PartialDate, Profile, Skill
from tailrd.rag.evidence import EvidenceSelector
from tailrd.skills import (
    canonical_skill,
    find_skills,
    looks_german,
    mentions,
    similar_hit,
    translate_skill_to_en,
)

log = get_logger("generate.cv")
MAX_JD_CHARS = 8000
MAX_RECENT_BULLETS = 4
MAX_OLD_BULLETS = 2
MIN_GROUP = 3
MAX_GROUP = 13
MAX_SKILL_GROUPS = 6
MAX_PROJECTS = 3
MAX_EXTRA_SKILLS = 6
MAX_PROJECT_TECH = 8
MIN_PROVEN_SKILLS = 8  # with fewer left, unproven skills stay: the profile is too thin to judge
OPTIONAL_RELEVANCE = 0.5
Order = Literal["chronological", "relevance"]
_POINT_CLOUD = re.compile(r"\bpoint[ -]clouds?\b", re.IGNORECASE)
_TITLE_TOKEN = re.compile(r"[a-z0-9äöüß+#]{3,}", re.IGNORECASE)
_GENERIC_TITLE_WORDS = frozenset(
    {
        "senior",
        "junior",
        "lead",
        "staff",
        "principal",
        "head",
        "chief",
        "intern",
        "internship",
        "praktikum",
        "praktikant",
        "werkstudent",
        "working",
        "student",
        "associate",
        "assistant",
        "specialist",
        "manager",
        "engineer",
        "ingenieur",
        "developer",
        "entwickler",
        "consultant",
        "berater",
        "analyst",
        "coordinator",
        "director",
        "officer",
        "member",
        "team",
        "part",
        "time",
        "full",
        "remote",
        "hybrid",
        "onsite",
        "freelance",
        "contract",
        "temp",
        "temporary",
        "and",
        "for",
        "the",
        "with",
        "und",
        "für",
        "mit",
    }
)


class DraftBullet(TailrdModel):
    text: str
    source_ids: list[str] = Field(default_factory=list)


class DraftEntry(TailrdModel):
    id: str
    relevance: float = 0.5
    bullets: list[DraftBullet] = Field(default_factory=list)


class SkillTranslation(TailrdModel):
    """A ledger skill phrased in the CV language or the job's wording."""

    source: str
    label: str


class CvDraft(TailrdModel):
    """What the model returns. Structural facts (companies, dates, titles) are not part of it."""

    summary: str | None = None
    summary_sources: list[str] = Field(default_factory=list)
    experience: list[DraftEntry] = Field(default_factory=list)
    education: list[DraftEntry] = Field(default_factory=list)
    projects: list[DraftEntry] = Field(default_factory=list)
    skills: list[str] = Field(default_factory=list)
    skill_translations: list[SkillTranslation] = Field(default_factory=list)
    label_translations: list[SkillTranslation] = Field(default_factory=list)
    certifications: list[str] = Field(default_factory=list)


@dataclass
class CvResult:
    cv: CvContent
    ledger: Ledger
    source: Literal["llm", "rules"]
    warnings: list[str] = field(default_factory=list)
    repaired: int = 0  # how many repair rounds were needed
    replaced: list[str] = field(default_factory=list)  # lines swapped for the original wording
    flags: list[Flag] = field(default_factory=list)  # style points that remain


def _ym(d: PartialDate | None) -> str | None:
    if d is None:
        return None
    return f"{d.year}-{d.month:02d}" if d.month else str(d.year)


def _jd_terms(jd: JobDescription) -> list[str]:
    terms = [*jd.keywords, *find_skills(jd.raw_text)]
    return list(dict.fromkeys(t for t in terms if t))


def _score(text: str, terms: list[str]) -> int:
    # A point cloud is 3D data, not a match for "cloud".
    text, *terms = (_POINT_CLOUD.sub("pointcloud", x) for x in (text, *terms))
    return sum(1 for t in terms if mentions(text, t) or similar_hit(t, text))


def _domain_words(title: str) -> set[str]:
    return {w.lower() for w in _TITLE_TOKEN.findall(title) if w.lower() not in _GENERIC_TITLE_WORDS}


def experience_is_relevant(
    exp: Experience, jd: JobDescription, terms: list[str] | None = None
) -> bool:
    """Whether an experience entry belongs in the CV for this job.

    Regular entries (`include == "always"`) are always kept. Entries tagged `if_relevant` are
    kept when their title, technologies, or bullets meaningfully match the job posting.
    """
    if exp.include != "if_relevant":
        return True
    if _domain_words(jd.role_title) & _domain_words(exp.title):
        return True
    jd_terms = terms if terms is not None else _jd_terms(jd)
    if not jd_terms:
        return False
    exp_text = " ".join([exp.title, *(b.text for b in exp.bullets), *exp.technologies])
    hits = _score(exp_text, jd_terms)
    return hits >= 2 or (hits >= 1 and len(jd_terms) <= 3)


def _evidence_text(profile: Profile) -> str:
    """What the candidate wrote about their work, studies and projects (not the skills list)."""
    parts = [profile.summary or ""]
    for e in profile.experience:
        parts += [e.title, *(b.text for b in e.bullets), *e.technologies]
    for p in profile.projects:
        parts += [p.name, p.description, *p.technologies, *(b.text for b in p.bullets)]
    for d in profile.education:
        parts += [d.degree, d.field or "", *d.notes]
    parts += [c.name for c in profile.certifications]
    return "\n".join(parts)


def _is_backed(name: str, evidence: str) -> bool:
    """Whether a job, project or degree mentions the skill, or a part of a combined name such as
    "AWS (EC2, S3, Lambda)"."""
    parts = [name, *(p.strip() for p in re.split(r"[(),/&]", name))]
    return any(mentions(evidence, p) for p in parts if len(p) > 1)


def _is_asked(name: str, jd: JobDescription) -> bool:
    """Whether the posting names the skill, or something that means about the same."""
    text = f"{jd.role_title}\n{' '.join(jd.keywords)}\n{jd.raw_text}"
    return mentions(text, name) or bool(_score(name, _jd_terms(jd)) or similar_hit(name, text))


def _unproven_and_unasked(names: list[str], profile: Profile, jd: JobDescription) -> list[str]:
    """Skills that no job, project or degree shows and that this job does not ask for."""
    evidence = _evidence_text(profile)
    return [n for n in names if not _is_backed(n, evidence) and not _is_asked(n, jd)]


def _project_tech(names: list[str], jd: JobDescription) -> list[str]:
    """A long technology list cut to what the job asks for, then the first others, in order."""
    if len(names) <= MAX_PROJECT_TECH:
        return names
    terms = _jd_terms(jd)
    asked = [n for n in names if _score(n, terms)]
    others = [n for n in names if n not in asked][: max(0, MAX_PROJECT_TECH - len(asked))]
    return [n for n in names if n in asked or n in others]


def evidenced_skills(
    profile: Profile, jd: JobDescription, have: list[str], lang: Lang = "en"
) -> list[str]:
    """Skills and keywords the job asks for that the candidate's own experience, education or
    projects already mention, but that are missing from the skills list."""
    evidence = _evidence_text(profile)
    found: list[str] = []
    for term in _jd_terms(jd):
        if len(term) > 30 or len(term.split()) > 3 or not mentions(evidence, term):
            continue
        name = canonical_skill(term) or term.strip()
        if lang == "en":
            name = translate_skill_to_en(name)
            if looks_german(name):
                continue
        if any(mentions(h, name) or mentions(name, h) for h in (*have, *found)):
            continue
        found.append(name)
    return found[:MAX_EXTRA_SKILLS]


def _tailored_summary(
    profile: Profile, terms: list[str], lang: Lang, jd: JobDescription
) -> tuple[str, list[str]] | None:
    """A short summary built from real facts: the latest title plus the skills this job asks for."""
    included = [e for e in profile.experience if experience_is_relevant(e, jd, terms)]
    if not included or not terms:
        return None
    latest = max(included, key=lambda e: e.start.sort_key())
    matched = [
        (i, s.name) for i, s in enumerate(profile.skills, start=1) if _score(s.name, terms) > 0
    ][:4]
    if len(matched) < 2:
        return None
    names = [n for _, n in matched]
    listed = f"{', '.join(names[:-1])} {'und' if lang == 'de' else 'and'} {names[-1]}"
    text = (
        f"{latest.title} mit Erfahrung in {listed}, passend zu den Anforderungen dieser Stelle."
        if lang == "de"
        else f"{latest.title} with experience in {listed}, matching what this role asks for."
    )
    return text, [latest.id, *(f"skill-{i}" for i, _ in matched)]


def heuristic_draft(
    profile: Profile, jd: JobDescription, lang: Lang = "en", *, strict: bool = False
) -> CvDraft:
    """No-AI draft: the candidate's own bullets, ordered by overlap with the job's keywords.

    With `strict` it is a plain copy of the profile: own summary, every bullet, project and skill
    in the stored order.
    """
    terms = _jd_terms(jd)
    experience: list[DraftEntry] = []
    for e in profile.experience:
        if not experience_is_relevant(e, jd, terms):
            continue
        scored = [
            (_score(f"{b.text} {' '.join(e.technologies)}", terms), i, b.full_text)
            for i, b in enumerate(e.bullets)
        ]
        best = max((s for s, _, _ in scored), default=0)
        if not strict:
            scored.sort(key=lambda t: (-t[0], t[1]))
        relevance = min(1.0, 0.2 + 0.2 * best)
        if e.include == "if_relevant":
            relevance = max(OPTIONAL_RELEVANCE, relevance)
        experience.append(
            DraftEntry(
                id=e.id,
                relevance=relevance,
                bullets=[
                    DraftBullet(text=t, source_ids=[f"{e.id}.b{i + 1}"]) for _, i, t in scored
                ],
            )
        )
    names = [s.name for s in profile.skills]
    skills = names if strict or not terms else sorted(names, key=lambda n: -_score(n, terms))
    projects = [
        DraftEntry(
            id=p.id,
            relevance=min(
                1.0,
                0.2 + 0.2 * _score(f"{p.name} {p.description} {' '.join(p.technologies)}", terms),
            ),
        )
        for p in profile.projects
    ]
    if not strict:
        projects.sort(key=lambda p: -p.relevance)
    tailored = None if strict else _tailored_summary(profile, terms, lang, jd)
    summary, summary_sources = tailored or (
        profile.summary,
        ["summary"] if profile.summary else [],
    )
    return CvDraft(
        summary=summary,
        summary_sources=summary_sources,
        experience=experience,
        education=[DraftEntry(id=d.id, relevance=0.5) for d in profile.education],
        projects=projects if strict else projects[:MAX_PROJECTS],
        skills=skills,
        certifications=[c.id for c in profile.certifications],
    )


def page_target(profile: Profile, jd: JobDescription, today: date) -> Literal[1, 2]:
    senior = jd.seniority in ("senior", "lead")
    return 2 if senior or experience_years(profile.experience, today) >= 10 else 1


def _experience_items(
    profile: Profile,
    draft: CvDraft,
    ledger: Ledger,
    order: Order,
    shown: dict[str, str],
    lang: Lang,
    *,
    strict: bool = False,
) -> list[CvItem]:
    by_id = {d.id: d for d in draft.experience}
    texts = {e.id: e.text for e in ledger.entries}
    ranked = sorted(profile.experience, key=lambda e: e.start.sort_key(), reverse=True)
    items: list[tuple[Experience, CvItem]] = []
    included_rank = 0
    for e in ranked:
        entry = by_id.get(e.id)
        if e.include == "if_relevant" and (
            entry is None
            or entry.relevance < OPTIONAL_RELEVANCE
            or (not strict and not any(b.text.strip() for b in entry.bullets) and bool(e.bullets))
        ):
            continue
        limit = (
            len(e.bullets)
            if strict
            else MAX_RECENT_BULLETS
            if included_rank < 2
            else MAX_OLD_BULLETS
        )
        included_rank += 1
        bullets = [b for b in (entry.bullets if entry else []) if b.text.strip()][:limit]
        if not bullets:  # model skipped this job: fall back to the candidate's own wording
            bullets = [
                DraftBullet(text=texts[f"{e.id}.b{i + 1}"], source_ids=[f"{e.id}.b{i + 1}"])
                for i in range(min(len(e.bullets), 2))
            ]
        items.append(
            (
                e,
                CvItem(
                    title=shown.get(e.title.strip().casefold(), e.title),
                    subtitle=e.company,
                    location=(e.location or "")
                    if strict
                    else localize_place(e.location or "", lang),
                    start=_ym(e.start),
                    end=_ym(e.end),
                    open_end=e.end is None,
                    bullets=[b.text.strip() for b in bullets],
                    bullet_sources=[b.source_ids for b in bullets],
                    source_ids=[e.id],
                    relevance=entry.relevance if entry else 0.3,
                ),
            )
        )
    if order == "relevance":
        items.sort(key=lambda t: (-t[1].relevance, [-x for x in t[0].start.sort_key()]))
    return [item for _, item in items]


def _verified_skill_labels(
    draft: CvDraft, known: dict[str, str], evidence: str, lang: Lang = "en"
) -> dict[str, str]:
    """Map known skill (casefolded) -> verified localized/JD phrasing without inventing technologies."""
    labels_out: dict[str, str] = {}
    for item in draft.skill_translations:
        src_key = item.source.strip().casefold()
        label = item.label.strip()
        if src_key not in known or not label or len(label) > 45:
            continue
        if lang == "en":
            label = translate_skill_to_en(label)
            if looks_german(label):
                continue
        src_canon = canonical_skill(known[src_key])
        lbl_canon = canonical_skill(label)
        # Never allow mapping one known technology to a different one the candidate doesn't have.
        if lbl_canon and lbl_canon != src_canon and not mentions(evidence, lbl_canon):
            continue
        labels_out[src_key] = label
    return labels_out


# Words that carry a level or a qualification. A translated title has the same ones as the original.
_TITLE_LEVELS = (
    re.compile(r"senior", re.I),
    re.compile(r"junior", re.I),
    re.compile(
        r"intern(?:ship)?\b|trainee|praktik|student|studier|apprentice|auszubild|azubi|volont|"
        r"assist|help|helf|hilf",
        re.I,
    ),
    re.compile(
        r"lead|leit|\bhead\b|chief|manag|dire[ck]t|supervis|principal|vorstand|"
        r"founder|gründer|owner|inhaber",
        re.I,
    ),
    re.compile(
        r"fach|meister|\bmaster|bachelor|diplom|gelernt|ausgebildet|examin|qualifi|staatlich", re.I
    ),
)


_CEFR = re.compile(r"\b[ABC][12]\b", re.I)


def translatable_labels(profile: Profile) -> list[str]:
    """Texts printed as stored: job titles, skill headings, certificate names and language levels."""
    found = [e.title for e in profile.experience]
    found += [s.category for s in profile.skills if s.category]
    found += [c.name for c in profile.certifications]
    found += [x.level for x in profile.languages if not _CEFR.fullmatch(x.level.strip())]
    return list(dict.fromkeys(x.strip() for x in found if x.strip()))


def _same_level(source: str, label: str, lang: Lang) -> bool:
    # A German "Chef" leads, an English "chef" cooks.
    german, english = (label, source) if lang == "de" else (source, label)
    german = re.sub(r"chef", " leiter ", german, flags=re.I)
    return all(bool(p.search(german)) == bool(p.search(english)) for p in _TITLE_LEVELS)


def _verified_labels(draft: CvDraft, profile: Profile, lang: Lang) -> dict[str, str]:
    """Stored label (casefolded) -> its wording in the CV language. One that changes the level, a
    number or a technology is dropped, and the candidate's own wording stays."""
    known = {x.casefold(): x for x in translatable_labels(profile)}
    out: dict[str, str] = {}
    for item in draft.label_translations:
        source = known.get(item.source.strip().casefold())
        label = " ".join(item.label.split())
        if source is None or not label or len(label) > max(60, len(source)):
            continue
        if lang == "en" and looks_german(label):
            continue
        if not _same_level(source, label, lang):
            continue
        if {c.upper() for c in _CEFR.findall(label)} != {c.upper() for c in _CEFR.findall(source)}:
            continue
        if not set(re.findall(r"\d+", label)) <= set(re.findall(r"\d+", source)):
            continue
        if any(
            not mentions(source, s) and similar_hit(s, source) is None for s in find_skills(label)
        ):
            continue
        out[source.casefold()] = label
    return out


_TECH_ROLE = re.compile(
    r"\b(?:software|engineer|ingenieur|developer|entwickler|architect|architekt|"
    r"full[- ]?stack|backend|back[- ]?end|frontend|front[- ]?end|data|ml|ai|ki|"
    r"machine\s+learning|deep\s+learning|devops|mlops|cloud|platform|embedded|"
    r"systems?|robotics?|analytics?|scientist|research|automation|tech|it)\b",
    re.IGNORECASE,
)
_AI_CATEGORY = re.compile(
    r"\b(?:ai|ml|ki|llm|llms|agentic|agents?|machine\s+learning|deep\s+learning|"
    r"generative\s+ai|gen\s*ai|artificial\s+intelligence|künstliche\s+intelligenz)\b",
    re.IGNORECASE,
)
_AI_SKILL = re.compile(
    r"\b(?:langgraph|langchain|llm|llms|rag|ai\s+agents?|agentic|pytorch|tensorflow|"
    r"scikit-learn|transformers|openai|anthropic|huggingface|machine\s+learning|"
    r"deep\s+learning|computer\s+vision|nlp|mlops|prompt\s+engineering|vector\s+databases?)\b",
    re.IGNORECASE,
)


def _is_tech_role(jd: JobDescription) -> bool:
    return bool(_TECH_ROLE.search(f"{jd.role_title} {' '.join(jd.keywords[:10])}"))


def _is_ai_category(category: str | None) -> bool:
    return bool(category and _AI_CATEGORY.search(category))


def _ensure_ai_skills(
    groups: dict[str, list[str]],
    profile: Profile,
    jd: JobDescription,
    lang: Lang,
    *,
    strict: bool,
) -> dict[str, list[str]]:
    """For tech/engineering roles, always include AI/ML & Agentic skills if the profile has them."""
    if strict or not _is_tech_role(jd):
        return groups
    terms = _jd_terms(jd)
    evidence = _evidence_text(profile)
    shown = {n.casefold() for names in groups.values() for n in names}

    ai_cats: dict[str, list[tuple[int, Skill]]] = {}
    for idx, s in enumerate(profile.skills):
        if _is_ai_category(s.category) or (not s.category and _AI_SKILL.search(s.name)):
            cat = s.category or ("AI / ML" if lang == "en" else "KI / ML")
            if lang == "en" and cat:
                cat = translate_skill_to_en(cat)
            ai_cats.setdefault(cat, []).append((idx, s))

    for cat, entries in ai_cats.items():
        if groups.get(cat):
            continue
        ranked = sorted(
            entries,
            key=lambda t: (
                -_score(t[1].name, terms),
                not mentions(evidence, t[1].name),
                -(t[1].years or 0),
                t[0],
            ),
        )
        picks = [s.name for _, s in ranked if s.name.casefold() not in shown][:6]
        if picks:
            shown.update(n.casefold() for n in picks)
            groups[cat] = picks
    return groups


def _balanced_groups(
    groups: dict[str, list[str]],
    profile: Profile,
    jd: JobDescription,
    more: str,
    added: set[str],
    label_for: dict[str, str] | None = None,
) -> dict[str, list[str]]:
    """Each heading shows up to MAX_GROUP skills. One below MIN_GROUP gets more of the same category
    only when they fit: the job asks for them, or it asks for at least two skills of that category
    and the candidate's work backs them up. One stray match never pulls in unrelated skills."""
    terms = _jd_terms(jd)
    evidence = _evidence_text(profile)
    shown = {n.casefold() for names in groups.values() for n in names}
    labels_map = label_for or {}
    out: dict[str, list[str]] = {}
    for cat, names in groups.items():
        tail = [n for n in names if n.casefold() in added]  # evidenced extras stay
        names = [*[n for n in names if n.casefold() not in added][: MAX_GROUP - len(tail)], *tail]
        if len(names) < MIN_GROUP and not (more and cat == more):
            core = sum(1 for n in names if _score(n, terms) > 0) >= 2
            pool = [
                (i, s)
                for i, s in enumerate(profile.skills)
                if (s.category or "") == cat
                and s.name.casefold() not in shown
                and (_score(s.name, terms) > 0 or (core and _is_backed(s.name, evidence)))
            ]
            pool.sort(
                key=lambda t: (
                    -_score(t[1].name, terms),
                    not mentions(evidence, t[1].name),
                    -(t[1].years or 0),
                    t[0],
                )
            )
            fill = [s.name for _, s in pool[: MIN_GROUP - len(names)]]
            shown.update(n.casefold() for n in fill)
            names = [*names, *fill]
        out[cat] = names
    tech_role = _is_tech_role(jd)
    # A heading with nothing this job asks for goes, once enough fitting ones are there.
    fitting = {
        cat: names
        for cat, names in out.items()
        if (more and cat == more)
        or (tech_role and _is_ai_category(cat))
        or _score(
            " ".join([cat, *names, *(labels_map.get(n.casefold(), "") for n in names)]), terms
        )
    }
    if len(fitting) >= MIN_GROUP:
        out = fitting
    if len(out) > MAX_SKILL_GROUPS:

        def _skill_score(name: str) -> int:
            lbl = labels_map.get(name.casefold(), name)
            return max(_score(name, terms), _score(lbl, terms))

        ranked = sorted(
            enumerate(out.items()),
            key=lambda item: (
                -(
                    sum(1 for n in item[1][1] if _skill_score(n) > 0)
                    + (2 if tech_role and _is_ai_category(item[1][0]) else 0)
                ),
                -sum(_skill_score(n) for n in item[1][1]) - _score(item[1][0], terms),
                item[0],
            ),
        )
        out = dict(entry for _, entry in ranked[:MAX_SKILL_GROUPS])
    return out


def assemble_cv(
    profile: Profile,
    draft: CvDraft,
    lang: Lang,
    jd: JobDescription,
    ledger: Ledger,
    *,
    order: Order = "chronological",
    include_interests: bool = False,
    today: date | None = None,
    strict: bool = False,
    include_certifications: bool = True,
) -> CvContent:
    """Build the document. Structural facts come from the profile; only wording comes from the draft."""
    today = today or date.today()
    shown = {} if strict else _verified_labels(draft, profile, lang)
    sections: list[CvSection] = [
        CvSection(
            key="experience",
            items=_experience_items(profile, draft, ledger, order, shown, lang, strict=strict),
        )
    ]

    education = {d.id: d for d in draft.education}
    edu_items = []
    for d in sorted(
        profile.education,
        key=lambda x: (x.end or x.start or PartialDate(year=1950)).sort_key(),
        reverse=True,
    ):
        title = " ".join(p for p in (d.degree, d.field) if p)
        notes = [f"{n}" for n in d.notes]
        edu_items.append(
            CvItem(
                title=title,
                subtitle=d.institution,
                start=_ym(d.start),
                end=_ym(d.end),
                text=d.grade or "",
                bullets=notes,
                bullet_sources=[[f"{d.id}.n{i + 1}"] for i in range(len(notes))],
                source_ids=[d.id],
                relevance=education[d.id].relevance if d.id in education else 0.5,
            )
        )
    sections.append(CvSection(key="education", items=edu_items))

    project_by_id = {p.id: p for p in profile.projects}
    proj_items = []
    for entry in draft.projects:
        project = project_by_id.get(entry.id)
        if project is None:
            continue
        used = project.technologies if strict else _project_tech(project.technologies, jd)
        tech = f" ({', '.join(used)})" if used else ""
        proj_items.append(
            CvItem(
                title=project.name,
                text=f"{project.description}{tech}".strip(),
                bullets=[b.text.strip() for b in entry.bullets if b.text.strip()],
                bullet_sources=[b.source_ids for b in entry.bullets if b.text.strip()],
                source_ids=[project.id],
                relevance=entry.relevance,
            )
        )
    if not strict:
        proj_items.sort(key=lambda i: -i.relevance)
        proj_items = proj_items[:MAX_PROJECTS]
    sections.append(CvSection(key="projects", items=proj_items))

    known = {s.name.casefold(): s.name for s in profile.skills}
    for e in profile.experience:
        known.update({t.casefold(): t for t in e.technologies})
    label_for = (
        {}
        if strict
        else _verified_skill_labels(
            draft, known, f"{_evidence_text(profile)} {' '.join(known.values())}", lang=lang
        )
    )
    by_label = {lbl.casefold(): known[src_key] for src_key, lbl in label_for.items()}
    chosen_raw: list[str] = []
    for s in draft.skills:
        key = s.strip().casefold()
        if key in known:
            chosen_raw.append(known[key])
        elif key in by_label:
            chosen_raw.append(by_label[key])
    chosen = list(dict.fromkeys(chosen_raw))
    if not chosen:
        chosen = [s.name for s in profile.skills]
    if not strict:
        drop = set(_unproven_and_unasked(chosen, profile, jd))
        if len(chosen) - len(drop) >= MIN_PROVEN_SKILLS:
            chosen = [n for n in chosen if n not in drop]
    extra: list[str] = []
    if not strict:  # the draft's order stays; what the work backs up is added after it
        extra = evidenced_skills(profile, jd, chosen, lang=lang)
        chosen = [*chosen, *extra]
    category_of = {s.name.casefold(): s.category for s in profile.skills}
    more = labels(lang)["skills_more"] if any(category_of.get(n.casefold()) for n in chosen) else ""
    added = {e.casefold() for e in extra}
    further = {labels(code)["skills_more"].casefold() for code in ("de", "en")}
    groups: dict[str, list[str]] = {}
    headings: dict[str, str] = {}
    for name in chosen:
        cat = stored = category_of.get(name.casefold()) or more
        if (
            cat.casefold() in further
        ):  # the profile's own "further skills" heading joins the last one
            cat = labels(lang)["skills_more"]
        elif lang == "en" and not strict and cat:
            cat = translate_skill_to_en(cat)
        if stored.strip().casefold() in shown:
            headings[cat] = shown[stored.strip().casefold()]
        groups.setdefault(cat, []).append(name)
    if not strict:
        groups = _ensure_ai_skills(groups, profile, jd, lang, strict=strict)
        groups = _balanced_groups(groups, profile, jd, more, added, label_for)
    ordered = [c for c in groups if c.casefold() not in further]
    ordered += [c for c in groups if c.casefold() in further]  # "Further skills" is always last
    groups = {c: groups[c] for c in ordered}

    def _display_skill(name: str) -> str:
        shown = label_for.get(name.casefold(), name)
        return translate_skill_to_en(shown) if (lang == "en" and not strict) else shown

    skill_items: list[CvItem] = []
    for cat, names in groups.items():
        rendered = list(dict.fromkeys(_display_skill(n) for n in names))
        if lang == "en" and not strict:
            rendered = [r for r in rendered if not looks_german(r)]
        if rendered:
            skill_items.append(
                CvItem(title=headings.get(cat, cat), text=", ".join(rendered), relevance=1.0)
            )
    sections.append(CvSection(key="skills", items=skill_items))

    cert_ids = (
        (set(draft.certifications) or {c.id for c in profile.certifications})
        if include_certifications
        else set()
    )
    sections.append(
        CvSection(
            key="certifications",
            items=[
                CvItem(
                    title=shown.get(c.name.strip().casefold(), c.name),
                    subtitle=c.issuer or "",
                    start=_ym(c.date),
                    source_ids=[c.id],
                )
                for c in profile.certifications
                if c.id in cert_ids
            ],
        )
    )
    sections.append(
        CvSection(
            key="languages",
            items=[
                CvItem(
                    title=language_label(x.language, lang),
                    text=shown.get(x.level.strip().casefold(), level_label(x.level, lang)),
                )
                for x in profile.languages
            ],
        )
    )
    if include_interests and profile.interests:
        sections.append(
            CvSection(key="interests", items=[CvItem(text=", ".join(profile.interests))])
        )

    return CvContent(
        language=lang,
        summary=(draft.summary or "").strip() or None,
        summary_sources=draft.summary_sources,
        sections=[s for s in sections if s.items],
        page_target=page_target(profile, jd, today),
    )


def cv_request(
    jd: JobDescription,
    ledger: Ledger,
    lang: Lang,
    problems: list[Issue] | None,
    style: list[Flag] | None = None,
    printed: list[str] | None = None,
) -> LlmRequest:
    prompt = load_prompt("cv_write")
    language = "German" if lang == "de" else "English"
    parts = [
        f"Write all CV text in {language}."
        + (
            " Never include any German words, German phrases, or German skill names anywhere in the CV—"
            "translate every matching German skill or concept into natural English first "
            "(using `skill_translations` if the ledger skill is in German)."
            if lang == "en"
            else ""
        ),
        f"<job_posting>\n{jd.raw_text[:MAX_JD_CHARS]}\n</job_posting>",
        f"Candidate facts:\n{ledger.render()}",
    ]
    if printed:
        parts.append(
            f"Job titles, skill headings, certificates and language levels to put into {language} with "
            "`label_translations`:\n" + "\n".join(f"- {x}" for x in printed)
        )
    if problems:
        parts.append(
            "Your previous answer contained claims that the facts do not support. Fix them. "
            "Remove or reword each one so it only uses the facts:\n"
            + "\n".join(f"- {p.describe()}" for p in problems[:12])
        )
    if style:
        parts.append(
            "Your previous answer used wording that sounds like a template or an AI. Write these "
            "lines again in plain, specific words, keeping every fact, and do not use the flagged "
            "phrases anywhere:\n" + "\n".join(f"- {f.describe()}" for f in style[:12])
        )
    return LlmRequest(system=prompt.text, user="\n\n".join(parts), task="write", temperature=0.3)


def _sanitize(cv: CvContent, issues: list[Issue], profile: Profile, ledger: Ledger) -> list[str]:
    """Swap unsupported lines for the candidate's own wording, or drop them. Returns what changed."""
    texts = {e.id: e.text for e in ledger.entries}
    changed: list[str] = []
    bad: dict[tuple[str, int], set[int]] = {}
    summary_bad = False
    for issue in issues:
        if issue.where == "summary":
            summary_bad = True
        elif m := re.fullmatch(r"(\w+) item (\d+) bullet (\d+)", issue.where):
            bad.setdefault((m.group(1), int(m.group(2)) - 1), set()).add(int(m.group(3)) - 1)
    if summary_bad:
        cv.summary = profile.summary
        cv.summary_sources = ["summary"] if profile.summary else []
        changed.append("summary")
    for section in cv.sections:
        for idx, item in enumerate(section.items):
            fix = bad.get((section.key, idx))
            if not fix:
                continue
            new_bullets, new_sources = [], []
            for j, text in enumerate(item.bullets):
                sources = item.bullet_sources[j] if j < len(item.bullet_sources) else []
                if j not in fix:
                    new_bullets.append(text)
                    new_sources.append(sources)
                    continue
                original = texts.get(sources[0]) if sources else None
                if original and ".b" in sources[0]:
                    new_bullets.append(original)
                    new_sources.append(sources[:1])
                    changed.append(
                        f"{section.key} item {idx + 1} bullet {j + 1}: original wording used"
                    )
                else:
                    changed.append(f"{section.key} item {idx + 1} bullet {j + 1}: removed")
            item.bullets, item.bullet_sources = new_bullets, new_sources
    return changed


@dataclass
class CvRun:
    """One CV being written. The steps below are shared by `write_cv` and the LangGraph engine."""

    profile: Profile
    jd: JobDescription
    llm: LlmClient | None
    lang: Lang
    ledger: Ledger  # everything the CV may say; the output is verified against this
    sent: Ledger  # what the model sees (a relevant subset when facts must be trimmed)
    order: Order
    include_interests: bool
    max_repairs: int
    on_unresolved: Literal["raise", "fallback"]
    today: date | None
    on_progress: Callable[[str], None] | None
    strict: bool
    include_certifications: bool
    warnings: list[str] = field(default_factory=list)
    source: Literal["llm", "rules"] = "rules"
    draft: CvDraft | None = None
    cv: CvContent | None = None
    issues: list[Issue] = field(default_factory=list)
    style: list[Flag] = field(default_factory=list)  # stock phrases in what the model wrote
    repaired: int = 0

    def attempt(
        self, problems: list[Issue] | None, style: list[Flag] | None = None
    ) -> CvDraft | None:
        if self.llm is None:
            return None
        try:
            return self.llm.complete_json(
                cv_request(
                    self.jd,
                    self.sent,
                    self.lang,
                    problems,
                    style,
                    translatable_labels(self.profile),
                ),
                CvDraft,
            )
        except (LlmUnavailableError, LlmSchemaError, ConfigError) as exc:
            log.warning("CV draft failed: %s", exc.detail or exc.user_message)
            self.warnings.append(
                f"{exc.user_message} The CV was built from your own wording instead."
            )
            return None

    def build(self, draft: CvDraft) -> None:
        self.draft = draft
        self.cv = assemble_cv(
            self.profile,
            draft,
            self.lang,
            self.jd,
            self.ledger,
            order=self.order,
            include_interests=self.include_interests,
            today=self.today,
            strict=self.strict,
            include_certifications=self.include_certifications,
        )
        self.issues = verify_cv(self.cv, self.ledger)
        self.check_style(self.cv)

    def check_style(self, cv: CvContent) -> None:
        """Only the model's wording is checked; the candidate's own wording is left alone."""
        posting = posting_phrases(self.jd, self.ledger.text())
        self.style = scan_cv(cv, self.lang, posting) if self.source == "llm" else []


def cv_start(
    profile: Profile,
    jd: JobDescription,
    llm: LlmClient | None,
    lang: Lang,
    *,
    answers: list[tuple[str, str]] | None = None,
    order: Order = "chronological",
    include_interests: bool = False,
    max_repairs: int = 2,
    on_unresolved: Literal["raise", "fallback"] = "fallback",
    today: date | None = None,
    on_progress: Callable[[str], None] | None = None,
    strict: bool = False,
    include_certifications: bool = True,
    evidence: EvidenceSelector | None = None,
) -> CvRun:
    """First draft (model, or the candidate's own wording), assembled and verified."""
    if strict:
        llm = None
    ledger = build_ledger(profile, answers)
    run = CvRun(
        profile, jd, llm, lang, ledger, ledger, order, include_interests, max_repairs,
        on_unresolved, today, on_progress, strict, include_certifications,
    )  # fmt: skip
    if evidence is not None and llm is not None:
        selection = evidence(ledger, jd)
        run.sent = selection.ledger
        if note := selection.warning():
            run.warnings.append(note)
    if llm is not None:
        if on_progress:
            on_progress("Writing CV")
        run.draft = run.attempt(None)
        run.source = "llm" if run.draft else "rules"
    elif strict:
        run.warnings.append("The CV is a copy of your profile (CV content setting).")
    else:
        run.warnings.append("No AI model used: the CV uses your own wording, ordered by relevance.")
    run.build(run.draft or heuristic_draft(profile, jd, lang, strict=strict))
    return run


def cv_needs_repair(run: CvRun) -> bool:
    return bool(run.issues or run.style) and run.source == "llm" and run.repaired < run.max_repairs


def cv_repair(run: CvRun) -> bool:
    """Ask the model once more with the unsupported claims and the stock phrases. False when it
    gave no answer."""
    run.repaired += 1
    if run.on_progress:
        run.on_progress("Checking facts" if run.issues else "Checking wording")
    retry = run.attempt(run.issues, run.style)
    if retry is None:
        return False
    run.build(retry)
    return True


def cv_finish(run: CvRun) -> CvResult:
    """Replace what is still unsupported by the candidate's own wording, or stop."""
    if run.cv is None:  # cv_start always builds one; this guards misuse of the steps
        raise VerificationError("The CV was not drafted.", detail="cv_finish before cv_start")
    cv, issues = run.cv, run.issues
    replaced: list[str] = []
    if issues:
        if run.on_unresolved == "raise":
            raise VerificationError(
                "Some lines could not be backed by your facts: "
                + "; ".join(i.describe() for i in issues[:6]),
                detail="\n".join(i.describe() for i in issues),
            )
        replaced = _sanitize(cv, issues, run.profile, run.ledger)
        leftover = verify_cv(cv, run.ledger)
        if leftover:
            raise VerificationError(
                "Some lines could not be backed by your facts: "
                + "; ".join(i.describe() for i in leftover[:6]),
                detail="\n".join(i.describe() for i in leftover),
            )
        run.warnings.append(
            f"{len(replaced)} generated lines were not supported by your facts and were replaced."
        )
        # Replaced lines are the candidate's own wording now; check what is left.
        run.check_style(cv)
    # One note per phrase the model kept, so the person can find the line and change it.
    run.warnings += [f.message("CV") for f in run.style]

    if (
        run.source == "rules"
        and run.lang == "en"
        and any(re.search(r"[äöüß]", b) for s in cv.sections for i in s.items for b in i.bullets)
    ):
        run.warnings.append(
            "Your own wording is in German; without an AI model it is not translated."
        )
    included_exp_ids = {
        sid
        for s in cv.sections
        if s.key == "experience"
        for item in s.items
        for sid in item.source_ids
    }
    omitted_optional = [
        f"{e.title} at {e.company}"
        for e in run.profile.experience
        if e.include == "if_relevant" and e.id not in included_exp_ids
    ]
    if run.draft is not None and run.source == "llm":
        picked = {s.strip().casefold() for s in run.draft.skills}
        on_cv = " ".join(i.text for s in cv.sections if s.key == "skills" for i in s.items)
        names = [s.name for s in run.profile.skills if s.name.casefold() in picked]
        dropped = [
            n
            for n in _unproven_and_unasked(names, run.profile, run.jd)
            if n.casefold() not in on_cv.casefold()
        ]
        if dropped:
            run.warnings.append(
                "Skills left out, because the job does not ask for them and none of your jobs or "
                f"projects shows them: {', '.join(dropped)}."
            )
    if omitted_optional:
        run.warnings.append(
            "Skipped optional experience not relevant to this job: "
            + ", ".join(omitted_optional)
            + "."
        )
    return CvResult(
        cv, run.ledger, run.source, run.warnings, run.repaired, replaced, list(run.style)
    )


def write_cv(
    profile: Profile,
    jd: JobDescription,
    llm: LlmClient | None,
    lang: Lang,
    *,
    answers: list[tuple[str, str]] | None = None,
    order: Order = "chronological",
    include_interests: bool = False,
    max_repairs: int = 2,
    on_unresolved: Literal["raise", "fallback"] = "fallback",
    today: date | None = None,
    on_progress: Callable[[str], None] | None = None,
    strict: bool = False,
    include_certifications: bool = True,
    evidence: EvidenceSelector | None = None,
) -> CvResult:
    """Draft, assemble, verify, repair. Unsupported lines never reach the finished CV.

    With `strict` the CV is a plain copy of the profile and no model is asked.
    """
    run = cv_start(
        profile, jd, llm, lang, answers=answers, order=order,
        include_interests=include_interests, max_repairs=max_repairs,
        on_unresolved=on_unresolved, today=today, on_progress=on_progress, strict=strict,
        include_certifications=include_certifications, evidence=evidence,
    )  # fmt: skip
    while cv_needs_repair(run):
        if not cv_repair(run):
            break
    return cv_finish(run)
