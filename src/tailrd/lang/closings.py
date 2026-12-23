"""Salutation, closing, subject line and place/date line per language."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from tailrd.lang.dates import format_full_date
from tailrd.lang.places import localize_place
from tailrd.models.documents import Lang

CLOSING = {"de": "Mit freundlichen Grüßen", "en": "Kind regards"}
_FORM_TITLES = {"herr": "Herr", "frau": "Frau", "mr": "Mr", "mr.": "Mr", "ms": "Ms", "ms.": "Ms",
                "mrs": "Mrs", "mrs.": "Mrs", "miss": "Ms"}  # fmt: skip
_ACADEMIC = {"dr": "Dr.", "dr.": "Dr.", "prof": "Prof.", "prof.": "Prof."}


@dataclass(frozen=True)
class ContactName:
    form: str | None  # Herr, Frau, Mr, Ms, Mrs
    academic: str | None  # Dr., Prof.
    first: str
    last: str

    @property
    def full(self) -> str:
        return " ".join(p for p in (self.academic, self.first, self.last) if p)


def parse_contact(contact: str) -> ContactName:
    form: str | None = None
    academic: str | None = None
    rest: list[str] = []
    for token in contact.split():
        key = token.lower()
        if not rest and form is None and key in _FORM_TITLES:
            form = _FORM_TITLES[key]
        elif not rest and academic is None and key in _ACADEMIC:
            academic = _ACADEMIC[key]
        else:
            rest.append(token)
    last = rest[-1] if rest else ""
    return ContactName(form, academic, " ".join(rest[:-1]), last)


def salutation(contact: str | None, lang: Lang) -> str:
    """Salutation line including the comma. Without a usable name the neutral form is used."""
    name = parse_contact(contact) if contact and contact.strip() else None
    if name is None or not name.last:
        return "Sehr geehrte Damen und Herren," if lang == "de" else "Dear Hiring Team,"
    academic = f"{name.academic} " if name.academic else ""
    if lang == "de":
        if name.form == "Frau":
            return f"Sehr geehrte Frau {academic}{name.last},"
        if name.form == "Herr":
            return f"Sehr geehrter Herr {academic}{name.last},"
        return f"Guten Tag {name.full},"  # gender unknown: do not guess
    if name.form:
        return f"Dear {name.form} {academic}{name.last},"
    if name.academic:
        return f"Dear {name.academic} {name.last},"
    return f"Dear {name.full},"


def subject_line(
    role_title: str,
    job_id: str,
    lang: Lang,
    *,
    job_id_generated: bool = False,
    include_ref: bool = False,
) -> str:
    """DE: Bewerbung als <Titel> (Kennziffer <ID>); EN: Application for <Title> (Ref. <ID>).

    A generated ID is not a real reference, so it is left out unless the user asks for it."""
    show_ref = bool(job_id) and (not job_id_generated or include_ref)
    if lang == "de":
        base = f"Bewerbung als {role_title}"
        return f"{base} (Kennziffer {job_id})" if show_ref else base
    base = f"Application for {role_title}"
    return f"{base} (Ref. {job_id})" if show_ref else base


def place_date_line(place: str, d: date, lang: Lang) -> str:
    text = format_full_date(d, lang)
    return f"{localize_place(place.strip(), lang)}, {text}" if place.strip() else text
