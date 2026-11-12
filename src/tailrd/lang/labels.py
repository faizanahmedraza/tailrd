"""Section headings and field labels per language."""

from __future__ import annotations

from tailrd.models.documents import Lang

_DE = {
    "summary": "Profil",
    "experience": "Berufserfahrung",
    "education": "Ausbildung",
    "skills": "Kenntnisse",
    "skills_more": "Weitere Kenntnisse",
    "languages": "Sprachen",
    "projects": "Projekte",
    "certifications": "Zertifikate",
    "interests": "Interessen",
    "personal": "Persönliche Daten",
    "birth_date": "Geburtsdatum",
    "birth_place": "Geburtsort",
    "nationality": "Staatsangehörigkeit",
    "marital_status": "Familienstand",
    "native": "Muttersprache",
    "enclosures": "Anlagen",
    "start_date": "Eintrittstermin",
    "grade": "Note",
    "phone": "Telefon",
    "email": "E-Mail",
}
_EN = {
    "summary": "Summary",
    "experience": "Experience",
    "education": "Education",
    "skills": "Skills",
    "skills_more": "Further skills",
    "languages": "Languages",
    "projects": "Projects",
    "certifications": "Certifications",
    "interests": "Interests",
    "personal": "Personal details",
    "birth_date": "Date of birth",
    "birth_place": "Place of birth",
    "nationality": "Nationality",
    "marital_status": "Marital status",
    "native": "native",
    "enclosures": "Enclosures",
    "start_date": "Earliest start",
    "grade": "Grade",
    "phone": "Phone",
    "email": "Email",
}
LABELS: dict[str, dict[str, str]] = {"de": _DE, "en": _EN}


def labels(lang: Lang) -> dict[str, str]:
    return LABELS[lang]


def level_label(level: str, lang: Lang) -> str:
    """Show 'native' as Muttersprache in German documents and the other way round."""
    if level.strip().lower() in {"native", "muttersprache", "muttersprachlich", "mother tongue"}:
        return LABELS[lang]["native"]
    return level
