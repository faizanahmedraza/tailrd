from datetime import date

import pytest

from tailrd.lang.closings import place_date_line
from tailrd.lang.places import localize_place
from tailrd.models.documents import Lang


@pytest.mark.parametrize(
    ("place", "lang", "expected"),
    [
        ("80802 Munich", "de", "80802 München"),
        ("Munich, Germany", "de", "München, Deutschland"),
        ("MÜNCHEN, Deutschland", "en", "Munich, Germany"),
        ("München", "de", "München"),
        ("Karachi, Pakistan", "de", "Karachi, Pakistan"),
        ("Neumünchen-Dorf", "en", "Neumünchen-Dorf"),
    ],
)
def test_places_are_named_in_the_document_language(place: str, lang: Lang, expected: str) -> None:
    assert localize_place(place, lang) == expected


def test_the_date_line_uses_it() -> None:
    assert place_date_line("Munich", date(2026, 12, 23), "de") == "München, 23.12.2026"
