"""Detect whether a job text is German or English."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

from langdetect import DetectorFactory, LangDetectException, detect_langs

DetectedLang = Literal["de", "en"]
DetectorFactory.seed = 0

_DE = set(
    [
        "der",
        "die",
        "das",
        "und",
        "ist",
        "nicht",
        "mit",
        "für",
        "auf",
        "sie",
        "wir",
        "ihr",
        "ihre",
        "ein",
        "eine",
        "einen",
        "einer",
        "eines",
        "von",
        "zu",
        "im",
        "den",
        "dem",
        "des",
        "auch",
        "oder",
        "bei",
        "aus",
        "sich",
        "werden",
        "wird",
        "sind",
        "sowie",
        "über",
        "nach",
        "um",
        "durch",
        "uns",
        "unser",
        "unsere",
        "dein",
        "deine",
        "du",
        "dich",
        "dir",
        "ab",
        "als",
        "wenn",
        "dass",
        "haben",
        "kannst",
        "bringst",
        "mindestens",
        "sehr",
        "gute",
        "gutes",
        "erfahrung",
        "kenntnisse",
        "aufgaben",
        "bewerbung",
        "stelle",
        "unternehmen",
        "mitarbeiter",
        "arbeiten",
        "zusammen",
        "idealerweise",
        "bitte",
        "freuen",
        "suchen",
        "unseren",
        "unserem",
        "deiner",
        "deinen",
        "eigenverantwortlich",
    ]
)
_EN = set(
    [
        "the",
        "and",
        "is",
        "are",
        "with",
        "for",
        "you",
        "we",
        "our",
        "your",
        "to",
        "of",
        "a",
        "will",
        "have",
        "has",
        "be",
        "as",
        "on",
        "at",
        "from",
        "that",
        "this",
        "or",
        "by",
        "experience",
        "skills",
        "team",
        "role",
        "work",
        "join",
        "looking",
        "ability",
        "strong",
        "must",
        "nice",
        "should",
        "including",
        "across",
        "responsibilities",
        "requirements",
        "apply",
        "please",
        "about",
        "us",
        "who",
        "what",
        "how",
        "their",
        "they",
        "it",
        "its",
        "not",
    ]
)
_DE_MARKERS = ("m/w/d", "(w/m/d)", "m/f/d", "(d/m/w)", "gmbh", "kennziffer", "berufserfahrung")
_WORD = re.compile(r"[a-zäöüß]+")


@dataclass(frozen=True)
class Detection:
    lang: DetectedLang
    confidence: float  # 0.0 (guess) to 1.0 (clear)


def detect_language(text: str) -> Detection:
    lowered = text.lower()
    tokens = _WORD.findall(lowered)
    de = sum(t in _DE for t in tokens) + 3 * sum(lowered.count(m) for m in _DE_MARKERS)
    de += sum(1 for t in tokens if re.search(r"[äöüß]", t))
    en = sum(t in _EN for t in tokens)
    total = de + en
    if total >= 8 and de != en:
        confidence = abs(de - en) / total
        if confidence >= 0.2:
            return Detection("de" if de > en else "en", round(min(1.0, confidence), 2))
    return _fallback(text, de, en)


def language_of_words(text: str) -> DetectedLang | None:
    """The language of one line by its small words, or None when it has too few or both kinds.
    `detect_language` guesses on a line full of tool names."""
    tokens = _WORD.findall(text.lower())
    de, en = sum(t in _DE for t in tokens), sum(t in _EN for t in tokens)
    return "de" if de >= 2 and not en else "en" if en >= 2 and not de else None


def _fallback(text: str, de: int, en: int) -> Detection:
    try:
        ranked = detect_langs(text)
    except LangDetectException:
        return Detection("de" if de > en else "en", 0.0)
    for item in ranked:
        if item.lang in ("de", "en"):
            return Detection(item.lang, round(min(0.5, float(item.prob)), 2))
    return Detection("en", 0.0)
