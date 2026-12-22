from pathlib import Path

import pytest

from tailrd.errors import PrivacyViolationError
from tailrd.llm.base import LlmRequest
from tailrd.llm.fake import FakeLlmClient
from tailrd.llm.payload import (
    GuardedLlmClient,
    build_ledger,
    check_request,
    preview,
    redact_personal,
)
from tailrd.models.profile import Profile, Reference
from tailrd.profile.edit import set_value
from tailrd.profile.rules import parse_with_rules

CV = (Path(__file__).parent.parent / "fixtures" / "cv_de.txt").read_text(encoding="utf-8")


def sensitive_profile() -> Profile:
    p = parse_with_rules(CV)
    for path, value in [
        ("personal.birth_date", "1990-01-31"),
        ("personal.birth_place", "Ulm"),
        ("personal.nationality", "Liechtensteinerin"),
        ("personal.marital_status", "verwitwet"),
        ("personal.gender", "Non-binary"),
        ("personal.pronouns", "He/Him"),
        ("personal.sexual_orientation", "Pansexual"),
        ("personal.disability", "Yes, I have a disability"),
        ("personal.veteran_status", "I am not a protected veteran"),
        ("personal.race", "Asian (Not Hispanic or Latino)"),
        ("personal.children_count", "2"),
        ("personal.photo_file", "photo.jpg"),
        ("personal.signature_file", "signature.png"),
        ("extras.salary_expectation", "99999 EUR"),
        ("extras.work_authorization", "EU citizen"),
    ]:
        p = set_value(p, path, value)
    return p.model_copy(
        update={
            "references": [
                Reference(
                    id="ref-1",
                    name="Dr. Markus Bauer",
                    relationship="Former Engineering Manager",
                    phone="+49 170 9876543",
                    email="markus.bauer@example.de",
                )
            ]
        }
    )


def test_ledger_contains_work_history_but_nothing_private() -> None:
    p = sensitive_profile()
    text = build_ledger(p, [("Kubernetes?", "Used it for a year")]).render()
    assert "Rheinwerk Logistik GmbH" in text and "REST-Schnittstellen" in text
    assert (
        "[exp-1] Softwareentwicklerin at Rheinwerk Logistik GmbH, München (2021-03 to present)"
        in text
    )
    assert "EU citizen" in text and "Confirmed by the candidate" in text
    for secret in (
        "Lena Schneider", "lena.schneider@example.de", "2345678", "Lindenstraße", "80331",
        "1990", "31.01", "Ulm", "Liechtensteinerin", "verwitwet", "Non-binary", "He/Him", "Pansexual",
        "Yes, I have a disability", "I am not a protected veteran", "Asian (Not Hispanic or Latino)",
        "photo.jpg", "signature.png", "99999",
        "Dr. Markus Bauer", "markus.bauer@example.de", "9876543", "Former Engineering Manager",
    ):  # fmt: skip
        assert secret not in text, secret


def test_every_ledger_entry_has_a_unique_id() -> None:
    led = build_ledger(sensitive_profile())
    ids = [e.id for e in led.entries]
    assert len(ids) == len(set(ids)) and "exp-1.b2" in ids and "skill-1" in ids


@pytest.mark.parametrize(
    "leak",
    [
        "Candidate Lena Schneider writes",
        "mail lena.schneider@example.de",
        "call +49 151 2345678",
        "call 0049 (151) 234 5678",
        "lives at Lindenstraße 12",
        "born 1990-01-31",
        "born 31.01.1990",
        "photo.jpg attached",
        "signature.png attached",
        "Reference: Dr. Markus Bauer",
        "mail markus.bauer@example.de",
        "call +49 170 9876543",
        "call 0049 (170) 987 6543",
    ],
)
def test_guard_blocks_personal_data(leak: str) -> None:
    p = sensitive_profile()
    client = GuardedLlmClient(FakeLlmClient(lambda _r: "{}"), p)
    with pytest.raises(PrivacyViolationError):
        client.complete_text(LlmRequest("system", f"text {leak} more"))
    with pytest.raises(PrivacyViolationError):
        check_request(LlmRequest(f"system {leak}", "user"), p)


def test_redact_personal_masks_reference_details() -> None:
    p = sensitive_profile()
    redacted = redact_personal(
        "Contact Dr. Markus Bauer at markus.bauer@example.de or +49 170 9876543.", p
    )
    assert "Dr. Markus Bauer" not in redacted
    assert "markus.bauer@example.de" not in redacted
    assert "+49 170 9876543" not in redacted


def test_guard_passes_clean_requests_and_preview_matches_what_is_sent() -> None:
    p = sensitive_profile()
    fake = FakeLlmClient(lambda _r: "ok")
    client = GuardedLlmClient(fake, p)
    user = build_ledger(p).render() + "\n\nJob: Backend developer in München"
    assert client.complete_text(LlmRequest("Write a CV.", user, "write")) == "ok"
    assert client.provider == "fake" and client.is_local
    shown = preview(fake.requests)
    assert user in shown and "Write a CV." in shown  # byte for byte
    # A city that is also the birth place is fine in job text; only exact private values are blocked.
    client.complete_text(LlmRequest("s", "Job location: Ulm"))
