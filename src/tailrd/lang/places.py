"""Places whose German and English names differ, so a document names them in its own language."""

from __future__ import annotations

import re

from tailrd.models.documents import Lang

EXONYMS = {
    "munich": "münchen", "cologne": "köln", "nuremberg": "nürnberg", "vienna": "wien",
    "zurich": "zürich", "germany": "deutschland", "austria": "österreich",
    "switzerland": "schweiz", "hanover": "hannover", "brunswick": "braunschweig",
    "bavaria": "bayern", "italy": "italien", "france": "frankreich", "spain": "spanien",
    "poland": "polen", "netherlands": "niederlande", "belgium": "belgien", "turkey": "türkei",
    "india": "indien", "greece": "griechenland",
}  # fmt: skip
_TO_EN = {de: en for en, de in EXONYMS.items()}


def localize_place(place: str, lang: Lang) -> str:
    """ "Munich, Germany" as "München, Deutschland" in a German document, and the other way round."""
    names = EXONYMS if lang == "de" else _TO_EN
    return re.sub(
        r"[^\W\d_]+",
        lambda m: names[m[0].lower()].capitalize() if m[0].lower() in names else m[0],
        place,
    )
