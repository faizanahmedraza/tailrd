"""Text helpers shared by the parsers: normalised containment checks."""

from __future__ import annotations

import re


def norm(s: str) -> str:
    """Lowercase and collapse everything that is not a letter or digit."""
    return re.sub(r"\W+", " ", s.casefold()).strip()


def present(haystack_norm: str, needle: str | None) -> bool:
    """Is needle contained in an already normalised haystack?"""
    return bool(needle) and norm(needle or "") in haystack_norm
