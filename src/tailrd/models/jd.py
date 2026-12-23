"""Job description model."""

from __future__ import annotations

import re
from typing import Literal

from pydantic import Field, ValidationInfo, field_validator

from tailrd.models.base import TailrdModel

Seniority = Literal["intern", "junior", "mid", "senior", "lead", "unknown"]
RequirementKind = Literal["tool", "cert", "language", "permit", "years", "domain", "soft"]
_LEGAL_FORM = re.compile(
    r"\b(?:[Gg]?[Gg]mb[Hh]|mbH|GMBH|AG|SE|KG|KGaA|UG|OHG|GbR|Ltd|Limited|Inc|LLC|Corp|plc|PLC)\b"
)


def names_company(contact: str, company: str = "") -> bool:
    """Whether a "contact" is really a company: it has a legal form or only words of the name."""
    words = set(re.findall(r"\w+", contact.casefold()))
    return bool(_LEGAL_FORM.search(contact)) or (
        bool(words) and words <= set(re.findall(r"\w+", company.casefold()))
    )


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

    @field_validator("contact_person")
    @classmethod
    def _contact_is_a_person(cls, value: str | None, info: ValidationInfo) -> str | None:
        """Also cleans jobs saved before the posting reader checked this."""
        return None if value and names_company(value, info.data.get("company", "")) else value
