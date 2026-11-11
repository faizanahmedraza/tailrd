"""Layout manifest: a layout is a folder with manifest.json, layout.html.j2 and style.css."""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from tailrd.models.base import TailrdModel

Kind = Literal["cv", "letter"]


class Margins(TailrdModel):
    top: float = 18
    right: float = 18
    bottom: float = 18
    left: float = 20


class PageSpec(TailrdModel):
    size: Literal["A4"] = "A4"
    margin_mm: Margins = Field(default_factory=Margins)


class FontSpec(TailrdModel):
    family: str = "Source Sans 3"
    size_pt: float = Field(default=10, ge=7, le=14)
    min_size_pt: float = Field(default=9, ge=7, le=14)


class ImageSpec(TailrdModel):
    supported: bool = False
    default: bool = False
    size_mm: tuple[float, float] = (35, 45)
    position: str = ""


class Manifest(TailrdModel):
    id: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    kind: Kind
    name: str
    description: str = ""
    languages: list[Literal["de", "en"]] = Field(min_length=1)
    page: PageSpec = Field(default_factory=PageSpec)
    font: FontSpec = Field(default_factory=FontSpec)
    photo: ImageSpec = Field(default_factory=ImageSpec)
    signature: ImageSpec = Field(default_factory=ImageSpec)
    images_allowed: list[Literal["photo", "signature"]] = Field(default_factory=list)
    ats_safe: bool = False
    sections: list[str] = Field(default_factory=list)
    personal_fields_allowed: list[str] = Field(default_factory=list)
    experience_order: Literal["chronological", "relevance"] = "chronological"
    max_pages: int = Field(default=2, ge=1, le=3)
    fold_marks: bool = False
