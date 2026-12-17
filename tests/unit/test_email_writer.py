"""Follow-up, thank-you and cold emails: drafted from the job and the sent letter, never sent."""

import json
from datetime import date
from pathlib import Path

import pytest

from tailrd.errors import ProfileValidationError
from tailrd.generate import email_writer
from tailrd.generate.email_writer import sent_letter, write_email
from tailrd.jd.extractor import extract_jd
from tailrd.llm.fake import FakeLlmClient
from tailrd.profile.rules import parse_with_rules
from tailrd.render.pdf import PdfReport

ROOT = Path(__file__).parent.parent.parent
PROFILE = parse_with_rules((ROOT / "tests/fixtures/cv_en.txt").read_text(encoding="utf-8"))
JD = extract_jd((ROOT / "samples/jd_en.txt").read_text(encoding="utf-8"), None).jd
LETTER = "My weekly sales dashboards in Power BI are used by 12 store managers at BrightMart."
BODY = "I applied on 2 December 2026. My dashboards at BrightMart are used by 12 store managers."


def llm(text: str = BODY) -> FakeLlmClient:
    return FakeLlmClient(lambda _r: json.dumps({"text": text, "source_ids": []}))


def test_follow_up_uses_the_letter_and_the_date_and_hides_the_name() -> None:
    fake = llm()
    r = write_email(PROFILE, JD, fake, "follow_up", letter=LETTER, sent_on=date(2026, 12, 2))
    head, greeting, *_ = r.text.split("\n\n")
    assert head.startswith("Subject: Follow-up: Application for ") and greeting.startswith("Dear ")
    assert BODY in r.text and r.text.endswith("Kind regards\nAlex Morgan")
    assert r.limit is None and r.warnings == []
    request = fake.requests[0]
    assert LETTER in request.user and "2 December 2026" in request.user
    assert "Alex Morgan" not in request.user and "form" not in request.system.split("\n")[0]


def test_invented_claims_are_left_out() -> None:
    r = write_email(
        PROFILE, JD, llm(BODY + " I also run 400 deployments a month."), "thank_you", letter=LETTER,
        sent_on=date(2026, 12, 2),
    )  # fmt: skip
    assert "400" not in r.text and any("400" in w for w in r.warnings)


def test_a_cold_email_needs_a_name_and_never_sends_it_to_the_model() -> None:
    with pytest.raises(ProfileValidationError, match="founder"):
        write_email(PROFILE, JD, llm(), "cold", letter=LETTER)
    fake = llm("My dashboards at BrightMart are used by 12 store managers. Could we talk?")
    r = write_email(PROFILE, JD, fake, "cold", letter=LETTER, recipient="Robin  Sommerfeld")
    assert "Dear Robin Sommerfeld," in r.text
    assert "Sommerfeld" not in fake.requests[0].user


def test_only_the_body_of_the_sent_letter_is_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert sent_letter(tmp_path, "en", PROFILE) == ""
    for name in ("Alex_CoverLetter_Analyst_DE.pdf", "Alex_CoverLetter_Analyst_EN.pdf"):
        (tmp_path / name).write_bytes(name.encode())
    page = "Alex Morgan\nMain Street 1\nDear Hiring Team,\nI build\ndashboards.\nKind regards\nAlex Morgan"  # fmt: skip

    def fake_pdf(data: bytes) -> PdfReport:
        return PdfReport(pages=1, text=page if data.endswith(b"_EN.pdf") else "", fonts=[])

    monkeypatch.setattr(email_writer, "analyse_pdf", fake_pdf)
    assert sent_letter(tmp_path, "en", PROFILE) == "I build dashboards."
