"""Parse dates found in CV text (DE and EN) into PartialDate."""

from __future__ import annotations

import re
from dataclasses import dataclass

from tailrd.models.profile import PartialDate

MONTHS: dict[str, int] = {
    "jan": 1, "januar": 1, "january": 1,
    "feb": 2, "februar": 2, "february": 2,
    "mar": 3, "mär": 3, "märz": 3, "maerz": 3, "march": 3,
    "apr": 4, "april": 4,
    "mai": 5, "may": 5,
    "jun": 6, "juni": 6, "june": 6,
    "jul": 7, "juli": 7, "july": 7,
    "aug": 8, "august": 8,
    "sep": 9, "sept": 9, "september": 9,
    "okt": 10, "oct": 10, "oktober": 10, "october": 10,
    "nov": 11, "november": 11,
    "dez": 12, "dec": 12, "dezember": 12, "december": 12,
}  # fmt: skip

_MONTH_NAMES = "|".join(sorted(MONTHS, key=len, reverse=True))
DATE_TOKEN = rf"(?:\d{{1,2}}[/.]\d{{4}}|\d{{4}}[-/](?:0?[1-9]|1[0-2])(?!\d)|(?:{_MONTH_NAMES})\.?\s+\d{{4}}|\d{{4}})"
_OPEN_END = r"(?:present|heute|gegenwart|today|now|aktuell|current|laufend)"

DATE_RE = re.compile(DATE_TOKEN, re.IGNORECASE)
RANGE_RE = re.compile(
    rf"(?P<s>{DATE_TOKEN})\s*(?:-|–|—|bis|to)\s*(?P<e>{DATE_TOKEN}|{_OPEN_END})",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class DateRange:
    start: PartialDate
    end: PartialDate | None  # None means present


def parse_partial_date(token: str) -> PartialDate | None:
    s = token.strip().rstrip(".")
    try:
        if m := re.fullmatch(r"(\d{1,2})[/.](\d{4})", s):
            return PartialDate(year=int(m[2]), month=int(m[1]))
        if m := re.fullmatch(r"(\d{4})[-/](\d{1,2})", s):
            return PartialDate(year=int(m[1]), month=int(m[2]))
        if m := re.fullmatch(r"([A-Za-zÄÖÜäöü]+)\.?\s+(\d{4})", s):
            month = MONTHS.get(m[1].casefold())
            return PartialDate(year=int(m[2]), month=month) if month else None
        if re.fullmatch(r"\d{4}", s):
            return PartialDate(year=int(s))
    except ValueError:
        return None
    return None


def find_range(text: str) -> tuple[DateRange, tuple[int, int]] | None:
    """First date range in text and its (start, end) span, or None."""
    for m in RANGE_RE.finditer(text):
        start = parse_partial_date(m["s"])
        if start is None:
            continue
        end_raw = m["e"]
        if re.fullmatch(_OPEN_END, end_raw, re.IGNORECASE):
            return DateRange(start, None), m.span()
        end = parse_partial_date(end_raw)
        if end is not None:
            return DateRange(start, end), m.span()
    return None


def find_last_date(text: str) -> tuple[PartialDate, tuple[int, int]] | None:
    found = None
    for m in DATE_RE.finditer(text):
        parsed = parse_partial_date(m.group())
        if parsed is not None:
            found = (parsed, m.span())
    return found
