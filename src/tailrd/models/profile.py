"""Profile: the user's master data, stored in data/profile/profile.json."""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Literal

from pydantic import Field, model_validator

from tailrd.models.base import TailrdModel

SCHEMA_VERSION = 1


class PartialDate(TailrdModel):
    year: int = Field(ge=1950, le=2100)
    month: int | None = Field(default=None, ge=1, le=12)

    def sort_key(self) -> tuple[int, int]:
        return (self.year, self.month or 0)


class Address(TailrdModel):
    street: str | None = None
    postal_code: str | None = None
    city: str | None = None
    country: str | None = None


class Link(TailrdModel):
    label: str
    url: str


class Bullet(TailrdModel):
    text: str
    metrics: list[str] = Field(default_factory=list)  # numbers the user supplied, verbatim

    @property
    def full_text(self) -> str:
        """The bullet with the user's own numbers appended when the text does not hold them yet."""
        extra = [m for m in self.metrics if m not in self.text]
        return self.text + (f" ({'; '.join(extra)})" if extra else "")


def split_full_name(full_name: str) -> tuple[str, str]:
    """Split a full name into (first_name, last_name) at the last whitespace."""
    parts = [p for p in full_name.strip().split() if p]
    if not parts:
        return "", ""
    if len(parts) == 1:
        return parts[0], ""
    return " ".join(parts[:-1]), parts[-1]


class Contact(TailrdModel):
    first_name: str = ""
    last_name: str = ""
    full_name: str = ""
    email: str | None = None
    phone: str | None = None
    address: Address = Field(default_factory=Address)
    links: list[Link] = Field(default_factory=list)

    @model_validator(mode="after")
    def _sync_names(self) -> Contact:
        first = self.first_name.strip()
        last = self.last_name.strip()
        full = self.full_name.strip()
        if first or last:
            full = " ".join(p for p in (first, last) if p)
        elif full:
            first, last = split_full_name(full)
        object.__setattr__(self, "first_name", first)
        object.__setattr__(self, "last_name", last)
        object.__setattr__(self, "full_name", full)
        return self


class Experience(TailrdModel):
    id: str
    company: str
    title: str
    location: str | None = None
    start: PartialDate
    end: PartialDate | None = None  # None means present
    bullets: list[Bullet] = Field(default_factory=list)
    technologies: list[str] = Field(default_factory=list)
    include: Literal["always", "if_relevant"] = "always"


class Education(TailrdModel):
    id: str
    institution: str
    degree: str
    field: str | None = None
    start: PartialDate | None = None
    end: PartialDate | None = None
    grade: str | None = None
    notes: list[str] = Field(default_factory=list)


class Project(TailrdModel):
    id: str
    name: str
    description: str = ""
    technologies: list[str] = Field(default_factory=list)
    url: str | None = None
    bullets: list[Bullet] = Field(default_factory=list)


class Skill(TailrdModel):
    name: str
    category: str | None = None
    level: str | None = None
    years: float | None = Field(default=None, ge=0, le=60)


class Certification(TailrdModel):
    id: str
    name: str
    issuer: str | None = None
    date: PartialDate | None = None


class LanguageSkill(TailrdModel):
    language: str
    level: str  # CEFR A1-C2 or "native"


class Extras(TailrdModel):
    work_authorization: str | None = None
    eu_work_permit: str | None = None  # one of profile.choices.WORK_PERMIT, or the user's own words
    relocation: str | None = None  # one of profile.choices.RELOCATION, or the user's own words
    work_mode: str | None = None  # onsite / hybrid / remote preference (profile.choices.WORK_MODE)
    location: str | None = None
    notice_period: str | None = None
    salary_expectation: str | None = None
    earliest_start: str | None = None
    # For application portals only; none of these is ever sent to an AI.
    permit_expires_on: date | None = None
    future_sponsorship: str | None = None  # profile.choices.SPONSORSHIP, or the user's own words
    salary_rule: str | None = None  # how to pick the number when a portal asks for one
    consent_talent_pool: str | None = None  # the consent fields: one of profile.choices.CONSENT
    consent_marketing: str | None = None
    consent_automated_screening: str | None = None


class Reference(TailrdModel):
    """Professional or personal reference contact. Stays local; never sent to the LLM."""

    id: str
    name: str
    relationship: str | None = None
    phone: str | None = None
    email: str | None = None


class Personal(TailrdModel):
    """Optional and excluded from the CV by default. Never sent to the LLM."""

    birth_date: date | None = None
    birth_place: str | None = None
    nationality: str | None = None
    marital_status: str | None = None
    gender: str | None = None
    pronouns: str | None = None
    sexual_orientation: str | None = None
    disability: str | None = None
    veteran_status: str | None = None
    race: str | None = None
    children_count: str | None = None
    photo_file: str | None = None  # file name inside data/profile/assets/
    signature_file: str | None = None


class Preferences(TailrdModel):
    preferred_language: Literal["de", "en", "both"] = "en"
    preferred_layout: str | None = (
        None  # None: pick by language (Lebenslauf for DE, International for EN)
    )
    default_place: str | None = None


class Profile(TailrdModel):
    schema_version: int = SCHEMA_VERSION
    contact: Contact = Field(default_factory=Contact)
    summary: str | None = None
    experience: list[Experience] = Field(default_factory=list)
    education: list[Education] = Field(default_factory=list)
    projects: list[Project] = Field(default_factory=list)
    skills: list[Skill] = Field(default_factory=list)
    certifications: list[Certification] = Field(default_factory=list)
    languages: list[LanguageSkill] = Field(default_factory=list)
    interests: list[str] = Field(default_factory=list)
    references: list[Reference] = Field(default_factory=list)
    extras: Extras = Field(default_factory=Extras)
    personal: Personal = Field(default_factory=Personal)
    preferences: Preferences = Field(default_factory=Preferences)
    updated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    @model_validator(mode="after")
    def _unique_ids(self) -> Profile:
        ids = [
            i.id
            for group in (
                self.experience,
                self.education,
                self.projects,
                self.certifications,
                self.references,
            )
            for i in group
        ]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate item ids")
        return self


class AnswerRecord(TailrdModel):
    """One entry of data/profile/answers.json."""

    id: str
    question_key: str
    question: str
    answer: str | None = None
    status: Literal["answered", "skipped"]
    save_to_profile: bool = False
    applies_to: str | None = None  # profile path if merged into the profile
    job_ref: str | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
