from pathlib import Path

import pytest

from tailrd.generate.verifier import check_text, verify_claim, verify_cv
from tailrd.llm.payload import build_ledger
from tailrd.models.documents import CvContent, CvItem, CvSection
from tailrd.profile.rules import parse_with_rules

FIX = Path(__file__).parent.parent / "fixtures"
EN = build_ledger(parse_with_rules((FIX / "cv_en.txt").read_text(encoding="utf-8")))
DE = build_ledger(parse_with_rules((FIX / "cv_de.txt").read_text(encoding="utf-8")))


def kinds(issues) -> set[str]:  # type: ignore[no-untyped-def]
    return {i.kind for i in issues}


@pytest.mark.parametrize(
    ("claim", "sources", "expected_kind"),
    [
        ("Cut report preparation time by 85% with automated SQL scripts.", ["exp-1.b2"], "number"),
        ("Built weekly dashboards in Tableau for 12 store managers.", ["exp-1.b1"], "term"),
        ("Built weekly dashboards at Globex for 12 store managers.", ["exp-1.b1"], "name"),
        ("Completed a Master degree in Statistics.", ["edu-1"], "degree"),
        ("Led a team of 7 analysts.", ["exp-1.b1"], "number"),
        ("Introduced Kubernetes based reporting.", ["exp-1.b1"], "term"),
        ("Deployed models with MLflow.", ["exp-1.b2"], "term"),
    ],
)
def test_seeded_fabrications_are_caught(claim: str, sources: list[str], expected_kind: str) -> None:
    issues = verify_claim(claim, sources, EN, "en", "test")
    assert expected_kind in kinds(issues), issues


@pytest.mark.parametrize(
    ("claim", "sources"),
    [
        ("Built weekly Power BI sales dashboards for 12 store managers.", ["exp-1.b1"]),
        (
            "Cut report preparation from 6 hours to 1 hour by automating SQL and Python scripts.",
            ["exp-1.b2"],
        ),
        ("Combined 3 source systems (POS, CRM, inventory) into one reporting model.", ["exp-1.b3"]),
        ("Prepared data in Python (pandas) for the forecasting team.", ["exp-2.b2"]),
        ("Studied Mathematics and Statistics at the University of Leeds.", ["edu-1"]),
    ],
)
def test_legitimate_rewording_passes(claim: str, sources: list[str]) -> None:
    assert verify_claim(claim, sources, EN, "en", "test") == []


def test_german_numbers_with_comma_and_rewording() -> None:
    ok = "Antwortzeit einer Kernabfrage von 1,8 s auf 0,4 s gesenkt (PostgreSQL-Indexierung)."
    assert verify_claim(ok, ["exp-1.b2"], DE, "de", "t") == []
    bad = "Antwortzeit um 90 % gesenkt."
    assert "number" in kinds(verify_claim(bad, ["exp-1.b2"], DE, "de", "t"))
    # German nouns are capitalised, so ordinary nouns must not be flagged as names.
    assert (
        verify_claim(
            "Entwicklung von Schnittstellen und Einführung von Tests.", ["exp-1.b1"], DE, "de", "t"
        )
        == []
    )


def test_claims_must_cite_existing_sources() -> None:
    assert kinds(verify_claim("Built dashboards.", [], EN, "en", "t")) == {"source"}
    assert kinds(verify_claim("Built dashboards.", ["exp-99.b1"], EN, "en", "t")) == {"source"}


def test_whole_ledger_mode_for_summary() -> None:
    ok = "Data analyst with 4 years of experience in retail analytics."
    assert verify_claim(ok, [], EN, "en", "summary", whole_ledger=True) == []
    bad = "Data analyst with 9 years of experience and an MBA."
    assert {"number", "degree"} <= kinds(
        verify_claim(bad, [], EN, "en", "summary", whole_ledger=True)
    )


def test_answers_in_the_ledger_count_as_evidence() -> None:
    ledger = build_ledger(
        parse_with_rules((FIX / "cv_en.txt").read_text(encoding="utf-8")),
        [("Experience with Terraform?", "Yes, I used Terraform for 2 years at BrightMart")],
    )
    claim = "Provisioned cloud infrastructure with Terraform."
    assert verify_claim(claim, ["ans-1"], ledger, "en", "t") == []
    assert "term" in kinds(verify_claim(claim, ["exp-1.b1"], EN, "en", "t"))


def test_verify_cv_checks_summary_and_bullets() -> None:
    cv = CvContent(
        language="en",
        summary="Analyst with 20 years of experience.",
        sections=[
            CvSection(
                key="experience",
                items=[
                    CvItem(
                        title="Data Analyst",
                        bullets=[
                            "Built dashboards for 12 store managers.",
                            "Saved 40 hours a week.",
                        ],
                        bullet_sources=[["exp-1.b1"], ["exp-1.b2"]],
                    )
                ],
            )
        ],
    )
    issues = verify_cv(cv, EN)
    assert [i.where for i in issues] == ["summary", "experience item 1 bullet 2"]
    assert "20" in issues[0].describe() or "20" in issues[0].text


def test_check_text_ignores_sentence_starts_and_generic_acronyms() -> None:
    assert (
        check_text("Worked with KPIs and APIs. Delivered reports.", "worked with kpi", "en", "t")
        == []
    )


def test_english_exonyms_of_german_names_are_accepted() -> None:
    text = "I have worked in Munich for five years."
    assert not kinds(verify_claim(text, ["exp-1"], DE, "en", "p1"))  # Muenchen is in the CV
    issues = verify_claim("I would move to Germany.", ["exp-1"], DE, "en", "p1")
    assert kinds(issues) == {"name"}  # nothing in the facts mentions Deutschland
    ok = verify_claim(
        "I would move to Germany.",
        ["exp-1"],
        DE,
        "en",
        "p1",
        name_evidence="Arbeitserlaubnis fuer Deutschland",
    )
    assert not ok
    assert kinds(verify_claim("I have worked in Paris.", ["exp-1"], DE, "en", "p1")) == {"name"}


@pytest.mark.parametrize(
    ("fact", "claim"),
    [
        ("Handled 50k+ daily events.", "Handled 50,000 daily events."),
        ("Handled 50,000 daily events.", "Handled 50k daily events."),
        ("Verarbeitet 50.000 Ereignisse.", "Verarbeitet 50000 Ereignisse."),
        ("Handled 1,500 daily events.", "Handled 1.5k daily events."),
    ],
)
def test_the_same_number_in_another_spelling_is_backed(fact: str, claim: str) -> None:
    assert check_text(claim, fact, "de", "t") == []


def test_a_different_number_is_reported_as_it_was_written() -> None:
    assert [i.text for i in check_text("Ran 60,000 jobs.", "Ran 50k jobs.", "en", "t")] == [
        "60,000"
    ]
    assert [i.text for i in check_text("Ran 60k jobs.", "Ran 50,000 jobs.", "en", "t")] == ["60k"]
    assert check_text("Ran 50,000 jobs.", "Ran 50 jobs.", "en", "t")
