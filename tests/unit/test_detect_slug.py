from pathlib import Path

import pytest

from tailrd.jd.slug import find_job_id, make_job_id
from tailrd.lang.detect import detect_language

SAMPLES = Path(__file__).parent.parent.parent / "samples"


def test_sample_jds_detected() -> None:
    de = detect_language((SAMPLES / "jd_de.txt").read_text(encoding="utf-8"))
    en = detect_language((SAMPLES / "jd_en.txt").read_text(encoding="utf-8"))
    assert (de.lang, en.lang) == ("de", "en")
    assert de.confidence > 0.5 and en.confidence > 0.5


@pytest.mark.parametrize(
    ("text", "lang"),
    [
        ("Wir suchen eine Projektleiterin (m/w/d) für unser Team in Hamburg.", "de"),
        ("We are looking for a project manager to join our team in Leeds.", "en"),
        ("Ihre Aufgaben: Sie betreuen Kunden und arbeiten mit dem Vertrieb zusammen.", "de"),
        ("Responsibilities include managing the backlog and working with engineers.", "en"),
    ],
)
def test_short_texts(text: str, lang: str) -> None:
    assert detect_language(text).lang == lang


def test_mixed_text_has_lower_confidence_than_clear_text() -> None:
    clear = detect_language((SAMPLES / "jd_en.txt").read_text(encoding="utf-8"))
    mixed = detect_language(
        "Wir suchen einen Data Engineer. You will work with Python, SQL and Spark. "
        "Du bringst Erfahrung mit. Strong communication skills are a must."
    )
    assert mixed.confidence < clear.confidence


def test_unclear_text_never_crashes() -> None:
    for text in ("", "12345", "Python SQL Docker"):
        assert detect_language(text).lang in ("de", "en")


def test_find_job_id() -> None:
    assert find_job_id("Kennziffer: IW-2026-118\nStandort") == "IW-2026-118"
    assert find_job_id("Reference: NA-2026-0417") == "NA-2026-0417"
    assert find_job_id("Job ID #R-4711.") == "R-4711"
    assert find_job_id("No identifier here") is None
    # ordinary words that contain a label must not become an id
    assert find_job_id("Nice to have: preferred experience with Docker") is None
    assert find_job_id("A reference letter helps. Reference: AB-12") == "AB-12"
    assert find_job_id("Job ID 4711") == "4711"
    # the company's commercial register number is not a job reference
    assert find_job_id("Job ID: HRB 14720\nEmployment type: FULL_TIME") is None
    assert find_job_id("Job ID: HRB14720\nReference: AB-12") == "AB-12"
    assert find_job_id("Reference: HRB-2026-118") == "HRB-2026-118"
    # a link is not a job reference
    assert find_job_id("Job ID: https://acme.example.com/job/68322003") is None
    assert find_job_id("Ref: www.acme.example.com/1\nJob ID: R-4711") == "R-4711"


def test_make_job_id() -> None:
    assert make_job_id("IW-2026/118", "A", "B") == ("IW-2026-118", False)
    a = make_job_id(None, "Acme GmbH", "Data Analyst")
    assert a == make_job_id("", "ACME GmbH", "data analyst")
    assert a[1] is True and a[0].startswith("ref-") and len(a[0]) == 10
    assert make_job_id(None, "Acme", "Other")[0] != a[0]
