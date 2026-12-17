"""Unit tests for the shared sentence splitter."""

import pytest

from tailrd.textutil import sentences


@pytest.mark.parametrize(
    "sentence",
    [
        "I hold an M.Eng. Robotics degree from Leeds.",
        "I finished my M.Eng. in Robotics.",
        "My B. Sc. Informatics thesis covered search.",
        "Ich nutze Werkzeuge, z. B. Docker und Python.",
        "Ich nutze Werkzeuge, z.B. Docker und Python.",
        "Das gelingt i. d. R. Teams mit klaren Zielen.",
        "We run tools, e.g. Docker, in the U.S. Midwest.",
        "Ich kann ab dem 1. Januar 2027 beginnen.",
        "Ich arbeite bei der Beispiel GmbH & Co. KG in Bonn.",
        "Dr. Weber leitet ca. 50 Personen.",
    ],
)
def test_abbreviations_do_not_end_a_sentence(sentence: str) -> None:
    assert sentences(sentence) == [sentence]
    assert sentences(f"{sentence} Danach kam mehr.") == [sentence, "Danach kam mehr."]


def test_real_sentence_ends_still_split() -> None:
    text = "I don't. We write C. It works with Node.js. Was it fast? Yes!  12 teams use it."
    assert sentences(text) == [
        "I don't.", "We write C.", "It works with Node.js.", "Was it fast?", "Yes!",
        "12 teams use it.",
    ]  # fmt: skip
    assert sentences("  ") == []
