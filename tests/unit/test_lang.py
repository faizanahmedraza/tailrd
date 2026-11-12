from datetime import date

import pytest

from tailrd.lang.closings import CLOSING, place_date_line, salutation, subject_line
from tailrd.lang.dates import (
    format_full_date,
    format_month,
    format_period,
    has_foreign_date_format,
)
from tailrd.lang.labels import labels, level_label

D = date(2026, 11, 7)


def test_german_dates() -> None:
    assert format_month("2021-03", "de") == "03/2021"
    assert format_month("2021", "de") == "2021"
    assert format_period("2021-03", None, "de", open_end=True) == "03/2021 – heute"
    assert format_period("2018-10", "2021-02", "de") == "10/2018 – 02/2021"
    assert format_full_date(D, "de") == "07.11.2026"
    assert place_date_line("München", D, "de") == "München, 07.11.2026"


def test_english_dates() -> None:
    assert format_month("2022-03", "en") == "Mar 2022"
    assert format_period("2022-03", None, "en", open_end=True) == "Mar 2022 – Present"
    assert format_period("2016", "2020", "en") == "2016 – 2020"
    assert format_full_date(D, "en") == "7 November 2026"
    assert place_date_line("Munich", D, "en") == "Munich, 7 November 2026"
    assert place_date_line("", D, "en") == "7 November 2026"


def test_bad_input_is_rejected() -> None:
    with pytest.raises(ValueError, match="not a year"):
        format_month("March 2022", "en")


def test_formatters_never_emit_the_other_languages_pattern() -> None:
    for month in range(1, 13):
        value = f"2022-{month:02d}"
        de = format_period(value, None, "de", open_end=True)
        en = format_period(value, None, "en", open_end=True)
        assert not has_foreign_date_format(de, "de"), de
        assert not has_foreign_date_format(en, "en"), en
    assert not has_foreign_date_format(format_full_date(D, "de"), "de")
    assert not has_foreign_date_format(format_full_date(D, "en"), "en")
    assert has_foreign_date_format("Mar 2022", "de") and has_foreign_date_format("03/2022", "en")


def test_headings_match_the_brief() -> None:
    de = labels("de")
    assert [de[k] for k in ("experience", "education", "skills", "languages", "projects", "certifications")] == [
        "Berufserfahrung", "Ausbildung", "Kenntnisse", "Sprachen", "Projekte", "Zertifikate",
    ]  # fmt: skip
    en = labels("en")
    assert [en[k] for k in ("experience", "education", "skills", "languages", "projects", "certifications")] == [
        "Experience", "Education", "Skills", "Languages", "Projects", "Certifications",
    ]  # fmt: skip
    assert set(de) == set(en)
    assert (
        level_label("native", "de") == "Muttersprache"
        and level_label("Muttersprache", "en") == "native"
    )
    assert level_label("C1", "de") == "C1"


@pytest.mark.parametrize(
    ("contact", "lang", "expected"),
    [
        (None, "de", "Sehr geehrte Damen und Herren,"),
        ("", "en", "Dear Hiring Team,"),
        ("Frau Katharina Brandt", "de", "Sehr geehrte Frau Brandt,"),
        ("Herr Max Mustermann", "de", "Sehr geehrter Herr Mustermann,"),
        ("Frau Dr. Katharina Brandt", "de", "Sehr geehrte Frau Dr. Brandt,"),
        ("Katharina Brandt", "de", "Guten Tag Katharina Brandt,"),
        ("Ms Priya Nair", "en", "Dear Ms Nair,"),
        ("Dr. Priya Nair", "en", "Dear Dr. Nair,"),
        ("Priya Nair", "en", "Dear Priya Nair,"),
        ("Herr Müller", "de", "Sehr geehrter Herr Müller,"),
    ],
)
def test_salutations(contact: str | None, lang: str, expected: str) -> None:
    assert salutation(contact, lang) == expected  # type: ignore[arg-type]


def test_subject_lines_and_closings() -> None:
    assert (
        subject_line("Data Analyst", "4711", "de") == "Bewerbung als Data Analyst (Kennziffer 4711)"
    )
    assert subject_line("Data Analyst", "4711", "en") == "Application for Data Analyst (Ref. 4711)"
    assert (
        subject_line("Data Analyst", "ref-ab12cd", "de", job_id_generated=True)
        == "Bewerbung als Data Analyst"
    )
    assert subject_line(
        "Data Analyst", "ref-ab12cd", "en", job_id_generated=True, include_ref=True
    ).endswith("(Ref. ref-ab12cd)")
    assert CLOSING == {"de": "Mit freundlichen Grüßen", "en": "Kind regards"}


def test_language_names_follow_the_document_language() -> None:
    from tailrd.lang.names import language_label

    assert (
        language_label("Deutsch", "en") == "German"
        and language_label("Englisch", "en") == "English"
    )
    assert (
        language_label("german", "de") == "Deutsch"
        and language_label("English", "de") == "Englisch"
    )
    assert language_label("Französisch", "en") == "French"
    assert language_label("Klingon", "en") == "Klingon"  # unknown names stay as typed
