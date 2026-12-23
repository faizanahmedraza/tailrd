"""The fixed set of variables a layout can use. Layouts never see the profile directly."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

from tailrd.errors import RenderError
from tailrd.lang.closings import parse_contact, place_date_line
from tailrd.lang.dates import format_full_date, format_month, format_period
from tailrd.lang.labels import labels, level_label
from tailrd.lang.places import localize_place
from tailrd.models.documents import ApplicationOptions, CvContent, Lang, LetterContent
from tailrd.models.jd import JobDescription
from tailrd.models.profile import Profile
from tailrd.profile.views import personal_for_cv
from tailrd.render.engine import Layout, image_data_uri
from tailrd.render.manifest import Manifest


class Formatter:
    """Language-bound formatting. A layout can only format dates through this object."""

    def __init__(self, lang: Lang) -> None:
        self.lang = lang

    def month(self, value: str | None) -> str:
        return format_month(value, self.lang) if value else ""

    def period(self, start: str | None, end: str | None, open_end: bool = False) -> str:
        return format_period(start, end, self.lang, open_end=open_end)

    def date(self, d: date) -> str:
        return format_full_date(d, self.lang)

    def level(self, level: str) -> str:
        return level_label(level, self.lang)


@dataclass(frozen=True)
class ContactView:
    name: str
    email: str
    phone: str
    address_lines: list[str] = field(default_factory=list)
    links: list[tuple[str, str]] = field(default_factory=list)


def contact_view(profile: Profile, lang: Lang) -> ContactView:
    c = profile.contact
    a = c.address
    town = " ".join(p for p in (a.postal_code, a.city) if p)
    places = (localize_place(x, lang) for x in (town, a.country) if x)
    lines = [x for x in (a.street, *places) if x]
    return ContactView(
        c.full_name, c.email or "", c.phone or "", lines, [(x.label, x.url) for x in c.links]
    )


@dataclass(frozen=True)
class Assets:
    """Local image files. They are read only here and never reach an LLM."""

    photo: Path | None = None
    signature: Path | None = None


def image_files(
    manifest: Manifest, options: ApplicationOptions, assets: Assets, *, signature: bool
) -> tuple[Path | None, Path | None]:
    """The photo and the signature a document shows: asked for, allowed by the layout, and stored."""
    want_photo = (
        options.include_photo and manifest.photo.supported and "photo" in manifest.images_allowed
    )
    want_sig = signature and manifest.signature.supported and "signature" in manifest.images_allowed
    return (
        assets.photo if want_photo else None,
        assets.signature if want_sig else None,
    )


def _images(
    layout: Layout, options: ApplicationOptions, assets: Assets, *, signature: bool
) -> dict[str, str | None]:
    photo, sig = image_files(layout.manifest, options, assets, signature=signature)
    return {
        "photo": image_data_uri(photo) if photo is not None else None,
        "signature": image_data_uri(sig) if sig is not None else None,
    }


def _check_language(layout: Layout, lang: Lang) -> None:
    if lang not in layout.manifest.languages:
        raise RenderError(f"Layout '{layout.manifest.id}' does not support {lang.upper()}.")


def cv_context(
    layout: Layout,
    cv: CvContent,
    profile: Profile,
    options: ApplicationOptions,
    assets: Assets,
    *,
    font_pt: float | None = None,
    line_spacing: float | None = None,
    gap_extra: float = 0.0,
) -> dict[str, Any]:
    _check_language(layout, cv.language)
    allowed = set(layout.manifest.personal_fields_allowed)
    personal = personal_for_cv(profile, {f for f in options.include_personal if f in allowed})
    lang = cv.language
    lab = labels(lang)
    formatter = Formatter(lang)
    shown = {
        lab[key]: (formatter.date(date.fromisoformat(val)) if key == "birth_date" else val)
        for key, val in personal.items()
    }
    return {
        "cv": cv,
        "lang": lang,
        "labels": lab,
        "fmt": formatter,
        "contact": contact_view(profile, lang),
        "personal": shown,
        "assets": _images(layout, options, assets, signature=options.include_signature),
        "place_date": place_date_line(options.place, options.date, lang),
        "full_name": profile.contact.full_name,
        "font_pt": font_pt or layout.manifest.font.size_pt,
        "font_family": options.font_family,
        "line_spacing": line_spacing or options.line_spacing,
        "gap_extra": gap_extra,
    }


def letter_context(
    layout: Layout,
    letter: LetterContent,
    profile: Profile,
    jd: JobDescription,
    options: ApplicationOptions,
    assets: Assets,
    *,
    font_pt: float | None = None,
    line_spacing: float | None = None,
) -> dict[str, Any]:
    _check_language(layout, letter.language)
    lang = letter.language
    contact = parse_contact(jd.contact_person) if jd.contact_person else None
    recipient = [jd.company]
    if contact and contact.last:
        recipient.append(" ".join(p for p in (contact.form, contact.full) if p))
    use_signature = (
        options.include_signature if options.letter_signature is None else options.letter_signature
    )
    return {
        "letter": letter,
        "lang": lang,
        "labels": labels(lang),
        "fmt": Formatter(lang),
        "contact": contact_view(profile, lang),
        "recipient_lines": recipient,
        "place_date": place_date_line(options.place, options.date, lang),
        "assets": _images(layout, options, assets, signature=use_signature),
        "enclosures": options.attachments,
        "start_date": options.start_date,
        "full_name": profile.contact.full_name,
        "font_pt": font_pt or layout.manifest.font.size_pt,
        "font_family": options.font_family,
        "line_spacing": line_spacing or options.line_spacing,
    }
