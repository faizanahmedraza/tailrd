"""Date formats. One formatter per language, so documents cannot mix formats.

German: MM/JJJJ in periods, TT.MM.JJJJ for full dates. English: Mon YYYY in periods, 7 November 2026.
"""

from __future__ import annotations

import re
from datetime import date

from tailrd.models.documents import Lang

_EN_SHORT = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
_EN_LONG = [
    "January", "February", "March", "April", "May", "June", "July", "August", "September",
    "October", "November", "December",
]  # fmt: skip
OPEN_END = {"de": "heute", "en": "Present"}
DE_DATE_PATTERN = re.compile(r"\b\d{1,2}/\d{4}\b|\b\d{1,2}\.\d{1,2}\.\d{4}\b")
EN_DATE_PATTERN = re.compile(
    rf"\b(?:{'|'.join(_EN_SHORT + _EN_LONG)})\s+\d{{4}}\b|\b\d{{1,2}}\s+(?:{'|'.join(_EN_LONG)})\s+\d{{4}}\b"
)


def _split(value: str) -> tuple[int, int | None]:
    """'2022-03' -> (2022, 3); '2022' -> (2022, None)."""
    m = re.fullmatch(r"(\d{4})(?:-(\d{1,2}))?", value.strip())
    if not m:
        raise ValueError(f"not a year or year-month: {value!r}")
    return int(m.group(1)), (int(m.group(2)) if m.group(2) else None)


def format_month(value: str, lang: Lang) -> str:
    """Format '2022-03' or '2022' for a period: 03/2022 or Mar 2022."""
    year, month = _split(value)
    if month is None:
        return str(year)
    return f"{month:02d}/{year}" if lang == "de" else f"{_EN_SHORT[month - 1]} {year}"


def format_period(
    start: str | None, end: str | None, lang: Lang, *, open_end: bool = False, dash: str = "–"
) -> str:
    """'03/2021 – heute' or 'Mar 2022 – Present'. Either end may be missing."""
    s = format_month(start, lang) if start else ""
    e = OPEN_END[lang] if open_end else (format_month(end, lang) if end else "")
    if s and e:
        return f"{s} {dash} {e}"
    return s or e


def format_full_date(d: date, lang: Lang) -> str:
    """07.11.2026 or 7 November 2026."""
    if lang == "de":
        return f"{d.day:02d}.{d.month:02d}.{d.year}"
    return f"{d.day} {_EN_LONG[d.month - 1]} {d.year}"


def has_foreign_date_format(text: str, lang: Lang) -> bool:
    """Does the text contain a date pattern of the other language?"""
    other = EN_DATE_PATTERN if lang == "de" else DE_DATE_PATTERN
    return bool(other.search(text))
