"""Job description model."""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from tailrd.models.base import TailrdModel

Seniority = Literal["intern", "junior", "mid", "senior", "lead", "unknown"]
RequirementKind = Literal["tool", "cert", "language", "permit", "years", "domain", "soft"]


class Requirement(TailrdModel):
    text: str
    kind: RequirementKind = "domain"
    min_years: float | None = None
    level: str | None = None  # e.g. language level "C1"


class JobDescription(TailrdModel):
    company: str
    role_title: str
    job_id: str
    job_id_generated: bool = False
    location: str | None = None
    seniority: Seniority = "unknown"
    must_have: list[Requirement] = Field(default_factory=list)
    nice_to_have: list[Requirement] = Field(default_factory=list)
    keywords: list[str] = Field(default_factory=list)
    responsibilities: list[str] = Field(default_factory=list)
    contact_person: str | None = None
    language: Literal["de", "en"] = "en"
    no_photo_requested: bool = False
    raw_text: str = ""
    source_url: str | None = None
