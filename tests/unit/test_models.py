import pytest
from pydantic import ValidationError

from tailrd.models.analysis import AtsReport
from tailrd.models.documents import LetterContent
from tailrd.models.profile import Experience, PartialDate, Profile


def test_profile_round_trip() -> None:
    p = Profile(
        experience=[
            Experience(
                id="exp-1", company="Acme", title="Dev", start=PartialDate(year=2020, month=3)
            )
        ]
    )
    again = Profile.model_validate_json(p.model_dump_json())
    assert again == p


def test_extra_fields_forbidden() -> None:
    with pytest.raises(ValidationError):
        Profile.model_validate({"unknown": 1})


def test_duplicate_ids_rejected() -> None:
    e = Experience(id="x", company="A", title="T", start=PartialDate(year=2020))
    with pytest.raises(ValidationError):
        Profile(experience=[e, e])


def test_ats_breakdown_must_sum() -> None:
    with pytest.raises(ValidationError):
        AtsReport(score=80, breakdown={"keywords": 40, "structure": 10})
    assert AtsReport(score=50, breakdown={"a": 30, "b": 20}).score == 50


def test_letter_word_count() -> None:
    letter = LetterContent(
        language="en",
        subject="s",
        salutation="Dear Hiring Team,",
        paragraphs=["one two", "three"],
        closing="Kind regards",
    )
    assert letter.word_count == 3
