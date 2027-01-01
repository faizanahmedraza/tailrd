"""Text helpers shared by the parsers and writers: containment checks, sentence splitting."""

from __future__ import annotations

import re

# A sentence never goes on with a small letter, so "M.Eng. in Robotics" is no break.
_SENTENCE_GAP = re.compile(r"(?<=[.!?])\s+(?=[^\sa-zäöüß])")
# Abbreviations that a capital letter or a number may follow inside a sentence.
_ABBREVIATION = re.compile(
    r"""(?<![\w'’])(?:
        (?:[a-zäöü]\.\s?)+(?:[A-Z]\.)?                       # z. B., d. h., i. d. R., e.g., i.e.
      | (?:[A-Z]\.){2,}                                      # U.S., B.A.
      | [BM]\.\s?(?:Eng|Sc|A|Ed|Tech)\. | Ph\.\s?D\.
      | Dipl\.(?:\s?-?\s?[A-Z][a-z]+\.)?
      | (?:Dr|Prof|Mr|Mrs|Ms|Hr|Fr|St|Sr|Jr|Nr|[Cc]a|[Bb]zw|[Ii]nkl|[Gg]gf|[Ee]vtl|[Ss]og|[Vv]gl
          |[Aa]pprox|[Vv]s|Mio|Mrd|Tsd)\.
      | No\.(?=\s*\d) | Co\.(?=\s*KG)
      | \d{1,2}\.\s+(?:Jan|Feb|März|Apr|Mai|Jun|Jul|Aug|Sep|Okt|Nov|Dez)   # 1. Januar
    )""",
    re.VERBOSE,
)


# Characters nobody sees: soft hyphens, zero-width and direction marks, variation selectors, and
# the "tag" alphabet that spells text only a machine reads.
_INVISIBLE = re.compile(
    "[\u00ad\u200b-\u200f\u202a-\u202e\u2060-\u2069\ufe00-\ufe0f\ufeff"
    "\U000e0000-\U000e007f\U000e0100-\U000e01ef]+"
)


def strip_invisible(text: str) -> str:
    return _INVISIBLE.sub("", text)


def norm(s: str) -> str:
    """Lowercase and collapse everything that is not a letter or digit."""
    return re.sub(r"\W+", " ", s.casefold()).strip()


def present(haystack_norm: str, needle: str | None) -> bool:
    """Is needle contained in an already normalised haystack?"""
    return bool(needle) and norm(needle or "") in haystack_norm


def sentences(text: str) -> list[str]:
    """The sentences of a text. Abbreviations such as "M.Eng." or "z. B." do not end one."""
    text = text.strip()
    inside = [m.span() for m in _ABBREVIATION.finditer(text)]
    out: list[str] = []
    start = 0
    for gap in _SENTENCE_GAP.finditer(text):
        if any(a < gap.start() <= b for a, b in inside):
            continue
        out.append(text[start : gap.start()])
        start = gap.end()
    return [s for s in (*out, text[start:]) if s]
