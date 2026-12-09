"""CV text to Profile: LLM extraction, grounded against the source text, with a rule-based fallback."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from dataclasses import dataclass, field
from typing import Literal

from pydantic import Field

from tailrd.errors import ConfigError, LlmSchemaError, LlmUnavailableError
from tailrd.llm.base import LlmClient, LlmRequest
from tailrd.llm.prompt_loader import load_prompt
from tailrd.logging_setup import get_logger
from tailrd.models.base import TailrdModel
from tailrd.models.profile import (
    Bullet,
    Certification,
    Education,
    Experience,
    LanguageSkill,
    PartialDate,
    Profile,
    Project,
    Skill,
    split_full_name,
)
from tailrd.profile.rules import mask_contact, parse_with_rules
from tailrd.textutil import norm, present

log = get_logger("profile.parser")
AI_TIME_LIMIT_S = 90.0


class _Date(TailrdModel):
    year: int | None = None
    month: int | None = None

    def to_partial(self) -> PartialDate | None:
        if self.year is None:
            return None
        try:
            return PartialDate(year=self.year, month=self.month)
        except ValueError:
            return None


class _Exp(TailrdModel):
    company: str
    title: str
    location: str | None = None
    start: _Date = Field(default_factory=_Date)
    end: _Date = Field(default_factory=_Date)
    current: bool = False
    bullets: list[str] = Field(default_factory=list)
    technologies: list[str] = Field(default_factory=list)


class _Edu(TailrdModel):
    institution: str
    degree: str
    field: str | None = None
    start: _Date = Field(default_factory=_Date)
    end: _Date = Field(default_factory=_Date)
    grade: str | None = None


class _Proj(TailrdModel):
    name: str
    description: str = ""
    technologies: list[str] = Field(default_factory=list)


class _Cert(TailrdModel):
    name: str
    issuer: str | None = None
    date: _Date = Field(default_factory=_Date)


class _Skill(TailrdModel):
    name: str
    category: str | None = None


class _Lang(TailrdModel):
    language: str
    level: str = ""


class ParsedCv(TailrdModel):
    """Schema returned by the LLM. No ids and no contact details."""

    full_name: str | None = None
    summary: str | None = None
    experience: list[_Exp] = Field(default_factory=list)
    education: list[_Edu] = Field(default_factory=list)
    projects: list[_Proj] = Field(default_factory=list)
    skills: list[_Skill] = Field(default_factory=list)
    certifications: list[_Cert] = Field(default_factory=list)
    languages: list[_Lang] = Field(default_factory=list)
    interests: list[str] = Field(default_factory=list)


@dataclass
class ParseResult:
    profile: Profile
    source: Literal["llm", "rules"]
    warnings: list[str] = field(default_factory=list)


def _to_profile(parsed: ParsedCv, text_norm: str, warnings: list[str], rules: Profile) -> Profile:
    """Convert the LLM output, dropping anything that is not found in the CV text."""
    summary = parsed.summary if parsed.summary and norm(parsed.summary)[:40] in text_norm else None
    profile = Profile(summary=summary)
    rule_jobs = {norm(x.company): x for x in rules.experience}

    for e in parsed.experience:
        start = e.start.to_partial()
        end = None if e.current else e.end.to_partial()
        if start is None and (same := rule_jobs.get(norm(e.company))):
            start, end = same.start, (None if e.current else same.end)  # dates read by rules
        years_ok = start is not None and all(
            str(d.year) in text_norm for d in (start, end) if d is not None
        )
        if start is None or not (present(text_norm, e.company) and years_ok):
            warnings.append(
                f"Dropped experience '{e.title}, {e.company}': not found in the CV text."
            )
            continue
        profile.experience.append(
            Experience(
                id=f"exp-{len(profile.experience) + 1}",
                company=e.company,
                title=e.title,
                location=e.location,
                start=start,
                end=end,
                bullets=[Bullet(text=b) for b in e.bullets if b.strip()],
                technologies=[t for t in e.technologies if present(text_norm, t)],
            )
        )

    for d in parsed.education:
        if not present(text_norm, d.institution):
            warnings.append(
                f"Dropped education '{d.degree}, {d.institution}': not found in the CV text."
            )
            continue
        profile.education.append(
            Education(
                id=f"edu-{len(profile.education) + 1}",
                institution=d.institution,
                degree=d.degree,
                field=d.field,
                start=d.start.to_partial(),
                end=d.end.to_partial(),
                grade=d.grade if present(text_norm, d.grade) else None,
            )
        )

    for p in parsed.projects:
        if present(text_norm, p.name):
            profile.projects.append(
                Project(
                    id=f"proj-{len(profile.projects) + 1}",
                    name=p.name,
                    description=p.description,
                    technologies=[t for t in p.technologies if present(text_norm, t)],
                )
            )

    for s in parsed.skills:
        if present(text_norm, s.name):
            profile.skills.append(Skill(name=s.name, category=s.category))
        else:
            warnings.append(f"Dropped skill '{s.name}': not found in the CV text.")

    for c in parsed.certifications:
        if present(text_norm, c.name):
            profile.certifications.append(
                Certification(
                    id=f"cert-{len(profile.certifications) + 1}",
                    name=c.name,
                    issuer=c.issuer if present(text_norm, c.issuer) else None,
                    date=c.date.to_partial(),
                )
            )
        else:
            warnings.append(f"Dropped certification '{c.name}': not found in the CV text.")

    profile.languages = [
        LanguageSkill(language=x.language, level=x.level)
        for x in parsed.languages
        if present(text_norm, x.language)
    ]
    profile.interests = [i for i in parsed.interests if present(text_norm, i)]
    return profile


def parse_profile(
    text: str, llm: LlmClient | None, time_limit: float = AI_TIME_LIMIT_S
) -> ParseResult:
    """Parse CV text. Contact details always come from rules; the LLM never sees them.

    A slow AI model cannot block the page: after time_limit seconds the rules result is used."""
    rules = parse_with_rules(text)
    if llm is None:
        return ParseResult(
            rules, "rules", ["No AI model used: profile was read with simple rules."]
        )

    prompt = load_prompt("profile_parse")
    req = LlmRequest(
        system=prompt.text, user=f"CV text:\n<<<\n{mask_contact(text)}\n>>>", task="extract"
    )
    pool = ThreadPoolExecutor(max_workers=1)
    try:
        parsed = pool.submit(llm.complete_json, req, ParsedCv).result(timeout=time_limit)
    except FutureTimeout:
        log.warning("LLM parse took longer than %s s, using rules", time_limit)
        return ParseResult(
            rules,
            "rules",
            [
                f"The AI model did not answer within {int(time_limit)} seconds. "
                "Used simple rules instead; please review carefully."
            ],
        )
    except (LlmUnavailableError, LlmSchemaError, ConfigError) as exc:
        log.warning("LLM parse failed, using rules: %s", exc.detail or exc.user_message)
        return ParseResult(
            rules,
            "rules",
            [f"{exc.user_message} Used simple rules instead; please review carefully."],
        )
    finally:
        pool.shutdown(wait=False, cancel_futures=True)

    warnings: list[str] = []
    profile = _to_profile(parsed, norm(text), warnings, rules)
    profile.contact = rules.contact
    if parsed.full_name and present(norm(text), parsed.full_name):
        first, last = split_full_name(parsed.full_name)
        profile.contact.first_name = first
        profile.contact.last_name = last
        profile.contact.full_name = parsed.full_name.strip()
    return ParseResult(profile, "llm", warnings)
