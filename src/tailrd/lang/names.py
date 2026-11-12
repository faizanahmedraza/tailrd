"""Language names in German and English."""

from __future__ import annotations

LANG_ALIASES: dict[str, tuple[str, ...]] = {
    "english": ("english", "englisch"),
    "german": ("german", "deutsch"),
    "french": ("french", "französisch", "francais"),
    "spanish": ("spanish", "spanisch"),
    "italian": ("italian", "italienisch"),
}

# The name of each language as it is written in a German and in an English document.
DISPLAY: dict[str, dict[str, str]] = {
    "english": {"de": "Englisch", "en": "English"},
    "german": {"de": "Deutsch", "en": "German"},
    "french": {"de": "Französisch", "en": "French"},
    "spanish": {"de": "Spanisch", "en": "Spanish"},
    "italian": {"de": "Italienisch", "en": "Italian"},
}


def language_label(name: str, lang: str) -> str:
    """A known language written in the document's language; anything else is left as typed."""
    low = name.strip().lower()
    for key, aliases in LANG_ALIASES.items():
        if low in aliases:
            return DISPLAY[key].get(lang, name)
    return name
