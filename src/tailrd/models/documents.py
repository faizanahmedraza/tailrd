"""Generated document models and per-application options."""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import Field

from tailrd.models.base import TailrdModel
from tailrd.models.review import ReviewNote

Lang = Literal["de", "en"]
EmailKind = Literal["follow_up", "thank_you", "cold"]
PersonalField = Literal["birth_date", "birth_place", "nationality", "marital_status"]


class ApplicationOptions(TailrdModel):
    language: Literal["de", "en", "both"]
    layout: str
    letter_layout: str | None = None  # None: the standard letter layout of each language
    include_photo: bool
    include_signature: bool
    letter_signature: bool | None = None  # None follows include_signature
    place: str
    date: date
    include_personal: set[PersonalField] = Field(default_factory=set)
    include_interests: bool = False
    include_certifications: bool = True
    attachments: list[str] = Field(default_factory=list)
    start_date: str | None = None
    include_generated_ref: bool = False
    export_docx: bool = True
    include_letter: bool = True  # False: the CV only
    cv_one_page: bool = False  # False: the CV may run to as many pages as it needs
    cv_mode: Literal["tailored", "strict"] = "tailored"  # strict: plain copy of the profile
    review_panel: bool = False  # ask three AI critics for second opinions (never scored)
    font_family: str = "Source Sans 3"
    line_spacing: float = 1.3
    font_size_pt: float | None = None  # None: the layout's own size


class CvItem(TailrdModel):
    title: str = ""
    subtitle: str = ""  # company, institution, issuer
    location: str = ""
    start: str | None = None  # ISO year-month ("2022-03"); the renderer formats it per language
    end: str | None = None
    open_end: bool = False
    bullets: list[str] = Field(default_factory=list)
    bullet_sources: list[list[str]] = Field(default_factory=list)  # ledger ids per bullet
    text: str = ""  # free line (skills, languages)
    source_ids: list[str] = Field(default_factory=list)
    relevance: float = 0.0


class CvSection(TailrdModel):
    key: Literal[
        "summary", "experience", "education", "skills", "languages", "projects",
        "certifications", "interests",
    ]  # fmt: skip
    items: list[CvItem] = Field(default_factory=list)


class CvContent(TailrdModel):
    language: Lang
    summary: str | None = None
    summary_sources: list[str] = Field(default_factory=list)
    sections: list[CvSection] = Field(default_factory=list)
    page_target: Literal[1, 2] = 1


class LetterContent(TailrdModel):
    language: Lang
    subject: str
    salutation: str
    paragraphs: list[str]  # prose only, no bullet lists
    closing: str

    @property
    def word_count(self) -> int:
        return sum(len(p.split()) for p in self.paragraphs)


class DocumentRef(TailrdModel):
    """A generated file, named by kind only: file names carry the candidate's name."""

    kind: Literal["cv", "letter"]
    language: str
    format: str
    needs_edit: bool = Field(
        False, description="A plain template letter, not ready to send: rewrite or edit it first"
    )


class RunSummary(TailrdModel):
    """What a finished run produced, safe to show to an MCP client or keep in a checkpoint."""

    application_id: int | None
    output_folder: str = Field(description="Folder under the Tailrd output directory")
    documents: list[DocumentRef]
    ats_score: dict[str, int]
    recommendation: dict[str, str]
    keyword_match: dict[str, str] = Field(
        default_factory=dict, description="How well the CV matches the posting; not a chance"
    )
    interview_chance: dict[str, str] = Field(
        description="From the user's own tracker results for similar jobs"
    )
    warnings: list[str]
    updated_existing: bool
    second_opinions: dict[str, list[ReviewNote]] = Field(
        default_factory=dict, description="Review panel notes per language (AI, not scored)"
    )
