"""Tests for read-only Gmail scanning, DE/EN classification, matching, UI and CLI."""

from __future__ import annotations

import imaplib
from collections.abc import Iterator, Sequence
from datetime import UTC, date, datetime
from email.message import EmailMessage
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from tailrd.api.main import create_app
from tailrd.cli import app as cli_app
from tailrd.config import Settings, get_settings
from tailrd.doctor import run_checks
from tailrd.errors import MailError
from tailrd.mail.classify import classify
from tailrd.mail.gmail import GmailImapSource, body_text, find_mailboxes, parse_header
from tailrd.mail.match import best_match
from tailrd.mail.models import Folder, MailMessage
from tailrd.mail.service import apply_proposals, next_status, scan
from tailrd.models.application import Application, Status
from tailrd.tracker.db import connect as connect_tracker_db
from tailrd.tracker.repo import TrackerRepo

runner = CliRunner()


def _msg(
    *,
    key: str = "m1@example.com",
    folder: Folder = "primary",
    sender_name: str = "Acme Recruiting",
    sender_address: str = "jobs@acme.com",
    subject: str = "",
    body: str = "",
    day: date = date(2026, 12, 1),
) -> MailMessage:
    return MailMessage(
        key=key,
        folder=folder,
        sender_name=sender_name,
        sender_address=sender_address,
        subject=subject,
        body=body,
        received=datetime(day.year, day.month, day.day, 10, 0, tzinfo=UTC),
    )


def _add(
    repo: TrackerRepo,
    company: str,
    role: str,
    job_id: str = "ref-123456",
    status: Status = "applied",
) -> Application:
    return repo.add(
        Application(
            company=company,
            role=role,
            job_id=job_id,
            jd_hash=f"{company}-{role}-{job_id}",
            status=status,
            applied_on=date(2026, 11, 20) if status != "draft" else None,
        )
    )


# ---- Classification (DE & EN) -------------------------------------------------------------------


@pytest.mark.parametrize(
    ("subject", "body", "expected"),
    [
        (
            "Update on your application",
            "Thank you for applying. After careful review we will not be moving forward with your application.",
            "rejection",
        ),
        (
            "After your interview with us",
            "We enjoyed our interview, however we decided to move forward with other candidates.",
            "rejection",
        ),
        (
            "Update on your application",
            "Unfortunately, we are not able to invite you to a first interview at this time.",
            "rejection",
        ),
        (
            "Your application for Robotics Engineer",
            "Unfortunately, we are not moving your application to the first interview stage. We wish you all the best in your future career.",
            "rejection",
        ),
        (
            "Ihre Bewerbung",
            "Leider können wir Sie diesmal nicht zu einem Vorstellungsgespräch einladen.",
            "rejection",
        ),
        (
            "Application received - Software Developer",
            "Thank you for applying. If your profile matches, we will invite you to a first interview and share next steps.",
            "receipt",
        ),
        (
            "Eingangsbestätigung",
            "Vielen Dank für Ihre Bewerbung. Falls Ihr Profil passt, laden wir Sie gerne zu einem Vorstellungsgespräch ein.",
            "receipt",
        ),
        (
            "Thank you for applying to Mistral",
            "Thank you for submitting your application for the Senior Applied AI Engineer position at Mistral. "
            "Our Talent Acquisition Team will review your application, and if your qualifications match our requirements, "
            "we will reach out to you about next steps. We wish you all the best in your job search.",
            "receipt",
        ),
        (
            "Ihre Bewerbung ist eingegangen",
            "Vielen Dank für Ihre Bewerbung. Wir können Ihnen leider noch nicht sagen, wie lange die Prüfung dauert.",
            "receipt",
        ),
        (
            "Thank you for applying to Cohere!",
            "Thank you for applying to the AI Engineer - Cybersecurity role at Cohere! "
            "A member of our Talent team will review your application and be in touch if your qualifications "
            "match the requirements of the role. Unfortunately, due to the high volume of interest we've been "
            "receiving, we aren't able to personally respond to every candidate.",
            "receipt",
        ),
        (
            "Application received",
            "Thank you for applying. Our team will review your application and reach out if your profile matches. "
            "Unfortunately, due to high volume we cannot reply to every applicant. We wish you all the best in your job search.",
            "receipt",
        ),
        (
            "Indeed Application: Full-Stack Software Developer",
            "Application submitted. Your items were sent to Prehensio. Recommended jobs for you — manage your job alerts.",
            "receipt",
        ),
        (
            "Application sent: DevOps Engineer",
            "You've applied for DevOps Engineer at arculus. Subscribe to our newsletter or view recommended jobs.",
            "receipt",
        ),
        (
            "Your application at Cloover - Senior Software Engineer - Energy",
            "Your application for Senior Software Engineer - Energy is in. We'll review your profile and be in touch with next steps shortly. Thanks for your interest in Cloover.",
            "receipt",
        ),
        (
            'Your Application for the Position "MLOps Engineer" (Job ID: 32265)',
            "Hello, We are excited about your application for the open position of MLOps Engineer "
            "at CARIAD SE. We are now reviewing your documents. We will then get in touch with you.",
            "receipt",
        ),
        (
            "Danke für deine Bewerbung bei Isar Aerospace SE - Senior DevOps Engineer",
            "Hallo Faizan, vielen Dank für die Einreichung deiner Bewerbung als Senior DevOps "
            "Engineer. Wir werden Deine Bewerbung ausführlich prüfen und Dir zeitnah eine "
            "Rückmeldung geben.",
            "receipt",
        ),
        (
            "Eingang Ihrer Bewerbung für die Position bei Smart Systems Hub GmbH",
            "Sehr geehrte(r) Raza, Sie haben erfolgreich Ihre Bewerbung für folgende Position "
            "eingereicht: Python Software Engineer (m/w/d). In Kürze wird jemand Ihre "
            "Qualifikationen überprüfen.",
            "receipt",
        ),
        (
            "Your application as DevOps Engineer – Linux & Robotics Platforms at arculus GmbH",
            "Dear Faizan, Thank you for your application. We are carefully reviewing applications. "
            "We will contact you as soon as possible.",
            "receipt",
        ),
        (
            "Your application as Senior Full-Stack Engineer - Core Engine",
            "Dear Faizan, Thank you so much for applying and for your interest in joining us at "
            "Taktile! Our team is carefully reviewing each submission.",
            "receipt",
        ),
        (
            "Thank you for applying to Trustpilot",
            "Thank you for applying for the Software Engineer III position at Trustpilot. We can "
            "confirm that we have received your application. If we're going to progress your "
            "application, this is what you can typically expect: Interviews with the hiring team. "
            "Offer: Woohoo! Your offer may be subject to background checks. Details of any "
            "background checks will be set out in your offer letter.",
            "receipt",
        ),
        (
            "Your application for the position as Data Platform Engineer",
            "Thanks for applying to Acme! So what are the next steps?\n"
            "Application Review – Our team reviews your application.\n"
            "Get2Know Interview – An introductory conversation to learn more about you.\n"
            "Final Interview – A deeper conversation with leadership.\n"
            "Offer Stage – If successful, we will extend an offer and discuss the details.",
            "receipt",
        ),
        (
            "Our process",
            "Thanks for applying to Acme! Offer Stage – If successful, we'll extend an offer.",
            "receipt",
        ),
        (
            "Our process",
            "Thanks for applying to Acme! Offer: We will extend an offer to the best candidate.",
            "receipt",
        ),
        (
            "Great news",
            "Thanks for applying to Acme! We would like to extend an offer to you.",
            "offer",
        ),
        (
            "Your offer from Acme",
            "Thank you for your application and the great interviews. Please find attached your "
            "offer letter.",
            "offer",
        ),
        (
            "Next steps",
            "We are delighted to offer you the position of Backend Engineer.",
            "offer",
        ),
        (
            "Your written offer",
            "Thank you for applying. Here is your written offer for the role.",
            "offer",
        ),
        (
            "Ihre Bewerbung als Software Engineer",
            "Vielen Dank für Ihre Bewerbung. Leider müssen wir Ihnen mitteilen, dass wir Ihre Bewerbung nicht weiter berücksichtigen können.",
            "rejection",
        ),
        (
            "Acme - Thank you for your application as Senior Backend Engineer (m/w/d)",
            "Thank you for applying for the Senior Backend Engineer position at Acme. After "
            "careful consideration, we have unfortunately decided to continue the selection "
            "process with other candidates whose profiles align slightly better.",
            "rejection",
        ),
        (
            "Thank you from Acme",
            "Thank you for your interest in Acme and the Senior Rust Developer opportunity. After "
            "carefully considering your application, we wish to inform you that we won't be "
            "proceeding with your candidacy at this time.",
            "rejection",
        ),
        (
            "We received your application",
            "Thank you for applying to Acme. We have successfully received your application. "
            "Our hiring team will review your submission and will be in touch to arrange an "
            "interview if your application aligns with the role requirements.",
            "receipt",
        ),
        (
            "Absage - Entwickler",
            "Wir haben uns für einen anderen Kandidaten entschieden.",
            "rejection",
        ),
        (
            "Interview invitation - Backend Engineer",
            "We would love to invite you to an interview next week. Please share your availability.",
            "interview",
        ),
        (
            "Einladung zum Vorstellungsgespräch",
            "Gerne möchten wir Sie persönlich kennenlernen und zu einem ersten Gespräch einladen.",
            "interview",
        ),
        (
            "Formal job offer - Staff Engineer",
            "We are pleased to offer you the position of Staff Engineer.",
            "offer",
        ),
        (
            "Zusage & Vertragsangebot",
            "Wir freuen uns, Ihnen das Vertragsangebot für die Position zu senden.",
            "offer",
        ),
        (
            "Application received",
            "Thank you for applying to Acme. We have received your application and will review it.",
            "receipt",
        ),
        (
            "Eingangsbestätigung Ihrer Bewerbung",
            "Vielen Dank für Ihre Bewerbung. Sie erhalten bald eine Zu- oder Absage.",
            "receipt",
        ),
        (
            "Thank you for your interest in Dust",
            "Thank you for your interest in the Software Engineer position. While we were impressed "
            "by your background, we've decided to move forward with candidates whose experience "
            "more closely matches the specific requirements for this role.",
            "rejection",
        ),
        (
            "Ihre Bewerbung bei Acme",
            "Vielen Dank für Ihre Bewerbung. Wir haben uns entschieden, mit Kandidaten "
            "fortzufahren, deren Profil besser zur Stelle passt.",
            "rejection",
        ),
        (
            "Application received",
            "Thank you for applying. We will only move forward with candidates who meet the "
            "requirements and will contact you soon.",
            "receipt",
        ),
        (
            "Job alert: 12 new Python jobs for you",
            "Thank you for applying? New jobs matching your search at Acme!",
            None,
        ),
        (
            "Jobalarm: Neue Stellenangebote für Sie",
            "Passende Jobs bei Acme — jetzt bewerben!",
            None,
        ),
        (
            "Weekly team lunch",
            "See you at noon in the cafeteria.",
            None,
        ),
    ],
)
def test_classify_de_and_en(subject: str, body: str, expected: str | None) -> None:
    verdict = classify(_msg(subject=subject, body=body))
    if expected is None:
        assert verdict is None
    else:
        assert verdict is not None
        assert verdict.kind == expected
        assert verdict.evidence


@pytest.mark.parametrize("thanks", ["Thank you for applying. ", "Vielen Dank für Ihre Bewerbung. "])
@pytest.mark.parametrize(
    "text",
    [
        "Ihre Bewerbung für diese Position werden wir nicht im weiteren Auswahlprozess berücksichtigen.",
        "Wir haben uns entschieden, Ihre Bewerbung für diese Position nicht im weiteren Auswahlprozess zu berücksichtigen.",
        "Wir haben uns entschieden, Ihre Bewerbung nicht weiterzuverfolgen.",
        "Wir werden Ihre Bewerbung im weiteren Verfahren nicht berücksichtigen.",
        "Leider können wir Ihre Bewerbung nicht berücksichtigen.",
        "Wir haben uns für andere Bewerberinnen und Bewerber entschieden.",
        "Wir haben uns für einen anderen Bewerber entschieden.",
        "Wir können Ihnen die Stelle nicht anbieten.",
        "Wir möchten den Bewerbungsprozess mit dir nicht fortsetzen.",
        "Wir haben uns dazu entschieden, den Prozess nicht mit dir fortzuführen.",
        "Deine Bewerbung kam diesmal nicht in die nächste Runde.",
        "Wir haben beschlossen, deine Bewerbung nicht weiter zu verfolgen.",
        "Die Position ist nicht mehr verfügbar und wurde intern besetzt.",
        "Deshalb können wir dir heute keine Zusage geben.",
        "Wir müssen dir heute absagen.",
        "Wir haben uns gegen deine Bewerbung entschieden.",
        "Für Ihren weiteren beruflichen Weg wünschen wir Ihnen alles Gute. Ihr Profil passt leider nicht zu unseren Anforderungen.",
        "We have decided to pursue other applicants.",
        "We will not be moving your application forward.",
        "We've decided not to take your application further.",
        "We have decided not to go ahead with your application.",
        "Your application was not selected for this role.",
        "You have not been selected to continue.",
        "We are no longer considering your application.",
        "We've chosen to go with someone else.",
        "We won't be progressing your application.",
        "We are not able to move your application to the next stage.",
        "After careful consideration, your profile is not a match for this role.",
        "The role has been closed and we are no longer hiring for it.",
        "We decided to move forward with a candidate whose background is a closer fit.",
        "We have moved forward with other candidates.",
        "We have filled this position.",
        "We are sorry that you have not heard from us sooner. We will not be moving forward.",
        "If you have questions, please ask, but we have decided not to proceed.",
    ],
)
def test_common_rejection_wordings(thanks: str, text: str) -> None:
    verdict = classify(_msg(subject="Update", body=thanks + text))
    assert verdict is not None and verdict.kind == "rejection"


@pytest.mark.parametrize(
    "text",
    [
        "Wir werden Ihre Unterlagen sorgfältig prüfen und uns bei Ihnen melden. Viel Erfolg!",
        "Bitte beachten Sie, dass wir unvollständige Bewerbungen nicht berücksichtigen können.",
        "Bewerbungen per Post können nicht im Auswahlprozess berücksichtigt werden.",
        "Sollten wir uns gegen Ihre Bewerbung entscheiden, informieren wir Sie.",
        "Wir melden uns, sobald wir über den weiteren Auswahlprozess entschieden haben.",
        "Falls wir Ihre Bewerbung nicht berücksichtigen können, erhalten Sie eine Nachricht.",
        "If you have not been selected, you will hear from us.",
        "If your application is not selected, we will keep your details on file.",
        "We will review your application and get back to you. We do not move applications between roles.",
        "Due to volume, only selected candidates will be contacted.",
        "Ihre Bewerbung kann ohne Lebenslauf nicht berücksichtigt werden.",
        "Leider können wir dir noch keine Zusage geben, wir melden uns.",
        "Bitte senden Sie Ihre Bewerbung nicht per Post, sie kann sonst nicht berücksichtigt werden.",
        "Wir informieren Sie auch, wenn Ihre Bewerbung nicht berücksichtigt werden konnte.",
        "Once we have decided to move forward with a candidate, we will tell you.",
        "Will review your application as soon as we can. Unfortunately, if you have not heard from "
        "us after max 2 weeks, it means at the current stage we would not be able to move forward "
        "at the current stage. Due to the large number of applications we receive, unfortunately "
        "we cannot provide specific feedback to candidates who do not pass the review.",
        "If you don\u2019t hear from us within 3 weeks, your application was not successful.",
        "Please assume that we will not be moving forward if you haven't received a reply by then.",
        "Sollten Sie in 4 Wochen nichts von uns hören, konnten wir Ihre Bewerbung leider nicht "
        "berücksichtigen.",
    ],
)
def test_receipts_that_mention_a_rejection_stay_receipts(text: str) -> None:
    verdict = classify(_msg(subject="Update", body="Thank you for applying. " + text))
    assert verdict is not None and verdict.kind == "receipt"


# ---- Application matching -----------------------------------------------------------------------


def test_match_uses_domain_job_id_and_role_tiebreak(tmp_path: Path) -> None:
    repo = TrackerRepo(tmp_path / "t.db")
    a1 = _add(repo, "Infineon", "Senior Staff Engineer Verification", job_id="HRC1885618")
    a2 = _add(repo, "Infineon", "Cloud Platform Architect", job_id="HRC9999999")
    a3 = _add(repo, "Brose-Gruppe", "Softwarearchitekt Robotics", job_id="ref-abcdef")
    apps = repo.list_all()

    # Exact job reference distinguishes two roles at the same company.
    m1, also1 = best_match(
        apps,
        _msg(
            sender_name="Infineon Recruiting",
            sender_address="noreply@infineon.com",
            subject="Your application HRC1885618",
            body="We invite you to an interview.",
        ),
    )
    assert m1 is not None and m1.app.id == a1.id and also1 == []

    # Role words distinguish when no job id is in the email.
    m2, also2 = best_match(
        apps,
        _msg(
            sender_name="Infineon",
            sender_address="talent@infineon.com",
            subject="Cloud Platform Architect",
            body="We would like to schedule a video interview.",
        ),
    )
    assert m2 is not None and m2.app.id == a2.id and also2 == []

    # Ambiguous company-only mail lists the other application in also_ids.
    m3, also3 = best_match(
        apps,
        _msg(
            sender_name="Infineon Careers",
            sender_address="hr@infineon.com",
            subject="Update on your application",
            body="Thank you for applying.",
        ),
    )
    assert m3 is not None and m3.app.id in (a1.id, a2.id) and len(also3) == 1

    # Hyphenated / legal suffix company matches cleanly via domain.
    m4, _ = best_match(
        apps,
        _msg(
            sender_name="HR",
            sender_address="jobs@brose.com",
            subject="Rückmeldung",
            body="Einladung zum Vorstellungsgespräch.",
        ),
    )
    assert m4 is not None and m4.app.id == a3.id


def test_generic_company_name_does_not_false_match_other_company(
    tmp_path: Path, no_network: list[str]
) -> None:
    settings = Settings(_env_file=None, TAILRD_DATA_DIR=str(tmp_path / "data"))  # type: ignore[call-arg]
    repo = TrackerRepo(settings.data_dir / "tailrd.db")
    dev1 = _add(repo, "develop", "Founding Engineer", status="applied")
    dev2 = _add(repo, "develop", "Platform Engineer", status="applied")
    _add(
        repo,
        "HENSOLDT",
        "Software Engineer / Full Stack Developer",
        job_id="3679",
        status="rejected",
    )
    assert dev1.id is not None and dev2.id is not None

    # Email from HENSOLDT mentioning "Developer" and "Engineer" must NOT match "develop".
    hensoldt_mail = _msg(
        key="hensoldt-1",
        folder="trash",
        sender_name="HENSOLDT Career",
        sender_address="career@hensoldt.net",
        subject="Your application at HENSOLDT - 3679 Software Engineer / Full Stack Developer (w/m/d)",
        body="Unfortunately, we have to inform you that we won't be able to invite you.",
    )
    res = scan(settings, source=_FakeSource([hensoldt_mail]), today=date(2026, 12, 5))
    assert res.proposals == []
    # Even if HENSOLDT wasn't in the tracker at all, "develop" still must not match "Developer".
    m_only_dev, _ = best_match([dev1, dev2], hensoldt_mail)
    assert m_only_dev is None

    # An actual email sent by develop (sender domain or sender name) DOES still match.
    real_dev_mail = _msg(
        key="dev-1",
        folder="primary",
        sender_name="develop Recruiting",
        sender_address="jobs@develop.com",
        subject="Interview invitation - Founding Engineer",
        body="We invite you to an interview next week.",
    )
    m_real, _ = best_match([dev1, dev2], real_dev_mail)
    assert m_real is not None and m_real.app.id == dev1.id
    assert no_network == []


def test_draft_updates_from_ats_receipt_in_updates_tab(
    tmp_path: Path, no_network: list[str]
) -> None:
    settings = Settings(_env_file=None, TAILRD_DATA_DIR=str(tmp_path / "data"))  # type: ignore[call-arg]
    repo = TrackerRepo(settings.data_dir / "tailrd.db")
    mistral = _add(repo, "Mistral", "Senior Applied AI Engineer", status="draft")
    brose = _add(repo, "Brose-Gruppe", "Backend Entwickler", status="draft")
    assert mistral.id is not None and brose.id is not None

    src = _FakeSource(
        [
            _msg(
                key="ats-1",
                folder="updates",
                sender_name="No Reply",
                sender_address="no-reply@ashbyhq.com",
                subject="Thank you!",
                body="Thank you for your interest in joining Mistral. Your application as Applied AI Engineer was submitted.",
                day=date(2026, 12, 4),
            ),
            _msg(
                key="ats-de",
                folder="updates",
                sender_name="Karriereportal",
                sender_address="noreply@personio.de",
                subject="Bestätigung",
                body="Ihre Bewerbung als Backend Entwickler bei Brose ist bei uns eingegangen. Wir prüfen Ihre Bewerbung.",
                day=date(2026, 12, 5),
            ),
        ]
    )
    res = scan(settings, source=src, today=date(2026, 12, 5), auto_apply=True)
    assert "updates" in src.seen_folders
    assert len(res.applied) == 2 and all(a.done for a in res.applied)
    assert all(not a.proposal.misfiled for a in res.applied)
    assert repo.get(mistral.id).status == "applied"  # type: ignore[union-attr]
    assert repo.get(brose.id).status == "applied"  # type: ignore[union-attr]
    assert no_network == []


def test_draft_matches_portal_receipt_with_distinctive_body_company(
    tmp_path: Path, no_network: list[str]
) -> None:
    settings = Settings(_env_file=None, TAILRD_DATA_DIR=str(tmp_path / "data"))  # type: ignore[call-arg]
    repo = TrackerRepo(settings.data_dir / "tailrd.db")
    arculus = _add(
        repo,
        "arculus",
        "DevOps Engineer - Linux & Robotics Platforms (d/f/m)",
        job_id="2892713",
        status="draft",
    )
    cloover = _add(
        repo,
        "Cloover",
        "Senior Software Engineer - Energy",
        job_id="2902647",
        status="draft",
    )
    assert arculus.id is not None and cloover.id is not None

    src = _FakeSource(
        [
            _msg(
                key="portal-1",
                folder="all_mail",
                sender_name="JOIN",
                sender_address="noreply@join.com",
                subject="Application received",
                body="arculus GmbH has received your documents and will get back to you.",
                day=date(2026, 12, 4),
            ),
            _msg(
                key="portal-2",
                folder="updates",
                sender_name="Recruiting Portal",
                sender_address="noreply@jobs.example.com",
                subject="Bewerbungsbestätigung",
                body="Cloover hat Ihre Unterlagen erhalten. Ihre Bewerbung wurde weitergeleitet.",
                day=date(2026, 12, 5),
            ),
        ]
    )
    res = scan(
        settings,
        source=src,
        folders=("primary", "updates", "all_mail", "spam", "trash"),
        today=date(2026, 12, 5),
        auto_apply=True,
    )
    # Found by the company alone, so the user decides: nothing changes by itself.
    assert res.applied == [] and {p.app_id for p in res.proposals} == {arculus.id, cloover.id}
    assert all(p.check_first for p in res.proposals)
    assert repo.get(arculus.id).status == "draft"  # type: ignore[union-attr]
    assert no_network == []


@pytest.mark.parametrize(
    ("company", "sender_name", "body", "found"),
    [
        ("planetlabs", "Planet Talent Acquisition", "We reviewed your profile.", True),
        ("planetlabs", "", "Thank you for your interest in Planet and the time invested.", True),
        ("planetlabs", "", "Thank you for applying to Planet Labs.", True),
        ("planetlabs", "", "Thank you for applying to Acme. We help our planet.", False),
        ("planetlabs", "", "Thank you for your interest in Planet Sports.", False),
        ("togetherai", "Acme", "Thank you for applying to Acme. Together we grow.", False),
        ("togetherai", "Better Together Fund", "Thank you for applying.", False),
        ("OpenAI", "Open", "Thank you for applying.", False),
    ],
)
def test_name_joined_by_a_job_board_matches_its_short_form(
    company: str, sender_name: str, body: str, found: bool
) -> None:
    app = Application(company=company, role="Software Engineer", job_id="", jd_hash="x")
    message = _msg(sender_name=sender_name, sender_address="no-reply@us.greenhouse.io", body=body)
    assert (best_match([app], message)[0] is not None) is found


def test_reply_never_goes_to_an_application_sent_later(tmp_path: Path) -> None:
    repo = TrackerRepo(tmp_path / "tailrd.db")
    _add(repo, "Acme", "Data Engineer")  # applied on 2026-11-20
    text = "Unfortunately we will not be moving forward with your application at Acme."
    assert best_match(repo.list_all(), _msg(body=text, day=date(2026, 11, 18)))[0] is None
    assert best_match(repo.list_all(), _msg(body=text, day=date(2026, 11, 19)))[0] is not None


def test_recruiting_system_as_employer_does_not_get_other_companies_mail() -> None:
    app = Application(company="Ashby", role="Software Engineer", job_id="", jd_hash="x")
    body = "Thank you for applying as Software Engineer. Sent with Ashby."
    sender = "no-reply@ashbyhq.com"
    other = _msg(sender_name="Alan", sender_address=sender, subject="Alan", body=body)
    own = _msg(sender_name="Ashby Hiring Team", sender_address=sender, body=body)
    assert best_match([app], other)[0] is None
    assert best_match([app], own)[0] is not None


def test_everyday_word_in_a_company_name_must_be_written_as_a_name() -> None:
    app = Application(company="Future Electronics", role="Developer", job_id="", jd_hash="x")
    wish = _msg(sender_address="hr@other.com", body="We wish you all the best for the future.")
    named = _msg(sender_address="hr@other.com", body="Thank you for applying at Future.")
    assert best_match([app], wish)[0] is None
    assert best_match([app], named)[0] is not None


def test_ats_sender_local_part_names_the_company(tmp_path: Path) -> None:
    repo = TrackerRepo(tmp_path / "tailrd.db")
    siemens = _add(repo, "Siemens AG", "Software Engineer")
    other = _add(repo, "Bosch", "Software Engineer")
    mail = _msg(
        sender_name="Workday",
        sender_address="siemens@myworkday.com",
        subject="Update on your application",
        body="Unfortunately we will not be moving forward with your application.",
    )
    m, also = best_match([siemens, other], mail)
    assert m is not None and m.app.id == siemens.id and also == []
    assert "company in sender address" in m.reasons
    # A generic ATS local part ("noreply") names nobody.
    generic = mail.model_copy(update={"sender_address": "noreply@myworkday.com"})
    assert best_match([siemens, other], generic)[0] is None


def test_receipt_goes_to_the_role_it_names_at_a_company_with_two_applications(
    tmp_path: Path, no_network: list[str]
) -> None:
    settings = Settings(_env_file=None, TAILRD_DATA_DIR=str(tmp_path / "data"))  # type: ignore[call-arg]
    repo = TrackerRepo(settings.data_dir / "tailrd.db")
    devops = _add(
        repo,
        "arculus",
        "DevOps Engineer – Linux & Robotics Platforms (d/f/m)",
        job_id="2892713",
        status="draft",
    )
    _add(repo, "arculus", "Software Engineer Robotics (d/f/m)", job_id="2892585", status="applied")
    receipt = _msg(
        key="arculus-receipt", folder="trash", sender_name="arculus",
        sender_address="arculus-jobs@m.personio.de",
        subject="Your application as DevOps Engineer – Linux & Robotics Platforms (d/f/m) "
        "at arculus GmbH",
        body="Dear Faizan, Thank you for your application. We are carefully reviewing "
        "applications. We will contact you as soon as possible.",
        day=date(2026, 12, 5),
    )  # fmt: skip
    res = scan(settings, source=_FakeSource([receipt]), today=date(2026, 12, 5), auto_apply=True)
    assert [(a.proposal.app_id, a.done) for a in res.applied] == [(devops.id, True)]
    assert repo.get(devops.id).status == "applied"  # type: ignore[arg-type,union-attr]
    assert no_network == []


def test_tied_reply_goes_to_the_application_it_can_move(
    tmp_path: Path, no_network: list[str]
) -> None:
    settings = Settings(_env_file=None, TAILRD_DATA_DIR=str(tmp_path / "data"))  # type: ignore[call-arg]
    repo = TrackerRepo(settings.data_dir / "tailrd.db")
    draft = _add(repo, "Gamma", "Frontend Engineer", status="draft")
    _add(repo, "Gamma", "Mobile Engineer", status="applied")
    mail = _msg(key="g", sender_address="hr@gamma.com", subject="Application received",
                body="Thank you for applying.")  # fmt: skip
    res = scan(settings, source=_FakeSource([mail]), today=date(2026, 12, 5), auto_apply=True)
    # Still ambiguous, so it waits for review, but proposed for the draft it can move.
    assert res.applied == []
    assert [(p.app_id, p.proposed_status) for p in res.proposals] == [(draft.id, "applied")]
    assert len(res.proposals[0].also_ids) == 1
    assert no_network == []


def test_recorded_email_is_not_used_for_another_application(
    tmp_path: Path, no_network: list[str]
) -> None:
    settings = Settings(_env_file=None, TAILRD_DATA_DIR=str(tmp_path / "data"))  # type: ignore[call-arg]
    repo = TrackerRepo(settings.data_dir / "tailrd.db")
    _add(repo, "Gamma", "Frontend Engineer")
    second = _add(repo, "Gamma", "Mobile Engineer")
    mail = _msg(key="g1", sender_address="hr@gamma.com", subject="Gamma update",
                body="Unfortunately we will not be moving forward.")  # fmt: skip

    def proposed(*mails: MailMessage) -> list[int]:
        res = scan(settings, source=_FakeSource(list(mails)), today=date(2026, 12, 5))
        apply_proposals(settings, res.proposals)
        return [p.app_id for p in res.proposals]

    assert proposed(mail) == [second.id]
    # The same email again, now moved to Trash: the other application stays as it is.
    assert proposed(mail.model_copy(update={"folder": "trash"})) == []
    # An application the user set back is not rejected again by the email it already has.
    repo.set_status(second.id or 0, "applied", date(2026, 12, 5))
    assert proposed(mail) == []
    # A second rejection with the same subject on the same day is a new email.
    assert len(proposed(mail, mail.model_copy(update={"key": "g2"}))) == 1
    assert no_network == []


def test_recorded_emails_with_one_subject_are_told_apart_by_role(
    tmp_path: Path, no_network: list[str]
) -> None:
    settings = Settings(_env_file=None, TAILRD_DATA_DIR=str(tmp_path / "data"))  # type: ignore[call-arg]
    repo = TrackerRepo(settings.data_dir / "tailrd.db")
    sre = _add(repo, "Gamma", "Site Reliability Engineer")
    backend = _add(repo, "Gamma", "Backend Software Engineer")
    senior = _add(repo, "Gamma", "Senior Backend Software Engineer")
    note = "[Gmail 2026-12-01, Primary] Rejection: Gamma update"
    for app in (sre, backend):
        repo.set_status(app.id or 0, "rejected", date(2026, 12, 1), note)
    text = "Unfortunately we will not be moving forward with you as {}."
    mails = [
        _msg(
            key=role, sender_address="hr@gamma.com", subject="Gamma update", body=text.format(role)
        )
        for role in ("Site Reliability Engineer", "Backend Software Engineer")
    ]
    res = scan(settings, source=_FakeSource(mails), today=date(2026, 12, 5))
    assert res.proposals == [] and repo.get(senior.id or 0).status == "applied"  # type: ignore[union-attr]
    assert no_network == []


def test_first_word_of_a_name_in_another_address_is_not_the_company() -> None:
    soda = Application(company="Trust In SODA", role="Engineer", job_id="", jd_hash="x")
    rapid = Application(company="Rapid Data GmbH Beratung", role="Dev", job_id="", jd_hash="y")
    other = _msg(
        sender_name="", sender_address="jobs@trustpilot.com", subject="Trust Tech Engineer"
    )
    own = _msg(sender_name="", sender_address="jobs@rapid-data.de", subject="Update")
    assert best_match([soda, rapid], other)[0] is None
    match = best_match([soda, rapid], own)[0]
    assert match is not None and match.app is rapid


def test_job_board_mail_naming_another_employer_does_not_match_by_role() -> None:
    app = Application(
        company="Upvest", role="Senior Site Reliability Engineer", job_id="", jd_hash="x"
    )
    mail = _msg(sender_name="LinkedIn", sender_address="jobs-noreply@linkedin.com",
                subject="Your application to Senior Site Reliability Engineer (Auth0) at Okta")  # fmt: skip
    assert best_match([app], mail)[0] is None


def test_job_board_receipt_without_company_matches_a_specific_role(tmp_path: Path) -> None:
    repo = TrackerRepo(tmp_path / "tailrd.db")
    handos = _add(
        repo,
        "Prehensio",
        "Full-Stack Software Developer, HandOS Offline Platform (m/f/d)",
        status="draft",
    )
    _add(repo, "Other", "Full-Stack Software Developer (m/f/d)", status="draft")
    indeed = _msg(
        sender_name="Indeed Apply", sender_address="indeedapply@indeed.com",
        subject="Indeed Application: Full-Stack Software Developer, HandOS Offline Platform (m/f/d)",
        body="Your application has been submitted. Good luck!",
    )  # fmt: skip
    m, also = best_match(repo.list_all(), indeed)
    assert m is not None and m.app.id == handos.id and also == []
    assert m.reasons == ["role in subject"]
    # Only job boards and recruiting systems; a vague title or another sender matches nothing.
    vague = indeed.model_copy(update={"subject": "Indeed Application: Software Developer"})
    assert best_match(repo.list_all(), vague)[0] is None
    direct = indeed.model_copy(update={"sender_address": "hr@unknown-company.com"})
    assert best_match(repo.list_all(), direct)[0] is None


def test_scan_does_not_repeat_proposals_for_one_application(
    tmp_path: Path, no_network: list[str]
) -> None:
    settings = Settings(_env_file=None, TAILRD_DATA_DIR=str(tmp_path / "data"))  # type: ignore[call-arg]
    repo = TrackerRepo(settings.data_dir / "tailrd.db")
    acme = _add(repo, "Acme", "Backend Engineer", status="draft")
    assert acme.id is not None
    src = _FakeSource(
        [
            _msg(key="r1", sender_address="noreply@acme.com", subject="Application received",
                 body="Thank you for applying.", day=date(2026, 12, 1)),
            _msg(key="r2", folder="updates", sender_address="jobs@acme.com",
                 subject="Application confirmation", body="We received your application.",
                 day=date(2026, 12, 1)),
            _msg(key="rej", sender_address="jobs@acme.com", subject="Your application",
                 body="We regret to inform you that the position has been filled.",
                 day=date(2026, 12, 3)),
            _msg(key="late-receipt", sender_address="jobs@acme.com", subject="Application received",
                 body="Thank you for applying.", day=date(2026, 12, 4)),
        ]
    )  # fmt: skip
    res = scan(settings, source=src, folders=("primary", "updates"), today=date(2026, 12, 5))
    assert res.replies == 4
    # Pending review shows at most one (the latest, decisive) proposal per application.
    assert [(p.key, p.proposed_status) for p in res.proposals] == [("rej", "rejected")]
    applied = apply_proposals(settings, res.proposals, today=date(2026, 12, 5))
    assert all(a.done for a in applied)
    assert repo.get(acme.id).status == "rejected"  # type: ignore[union-attr]
    assert no_network == []


def test_linkedin_html_card_rejection_and_footer_isolation(
    tmp_path: Path, no_network: list[str]
) -> None:
    mp = EmailMessage()
    mp["From"] = "LinkedIn <jobs-noreply@linkedin.com>"
    mp["Subject"] = "Your application to Senior Backend Engineer (Berlin) at Triosys"
    mp["Date"] = "Mon, 14 Dec 2026 09:00:00 +0000"
    mp["Message-ID"] = "<li-triosys@linkedin.com>"
    # Stripped plain-text fallback (>40 chars) that omits the employer's rejection paragraph.
    mp.set_content(
        "Your update from Triosys\nSenior Backend Engineer (Berlin)\n"
        "View application status on LinkedIn: https://www.linkedin.com/comm/jobs/view/123456\n"
        "LinkedIn Corporation, 1000 W Maude Ave, Sunnyvale, CA."
    )
    mp.add_alternative(
        "<html><body>"
        "<h2>Your update from Triosys</h2>"
        "<p>Senior Backend Engineer (Berlin) · Triosys · Berlin, Germany</p>"
        "<p>Thank you for your interest in the Senior Backend Engineer (Berlin) position at "
        "Triosys in Berlin, Germany. Unfortunately, we will not be moving forward with your "
        "application, but we appreciate your time and interest in Triosys.</p>"
        "<p>Regards, Triosys</p>"
        "<h3>Top jobs looking for your skills</h3>"
        "<p>(Senior) Agentic AI Algorithm Engineer (w/m/d) - CARIAD · Munich, Bavaria, Germany</p>"
        "</body></html>",
        subtype="html",
    )
    extracted = body_text(mp.as_bytes())
    assert "will not be moving forward" in extracted

    msg = _msg(
        key="li-triosys",
        folder="primary",
        sender_name="LinkedIn",
        sender_address="jobs-noreply@linkedin.com",
        subject="Your application to Senior Backend Engineer (Berlin) at Triosys",
        body=extracted,
        day=date(2026, 12, 14),
    )
    verdict = classify(msg)
    assert verdict is not None and verdict.kind == "rejection"

    settings = Settings(_env_file=None, TAILRD_DATA_DIR=str(tmp_path / "data"))  # type: ignore[call-arg]
    repo = TrackerRepo(settings.data_dir / "tailrd.db")
    triosys = _add(repo, "Triosys", "Senior Backend Engineer (Berlin)", status="applied")
    cariad = _add(repo, "CARIAD SE", "Agentic AI Algorithm Engineer", status="applied")
    assert triosys.id is not None and cariad.id is not None

    # Matches Triosys and auto-updates it to rejected.
    res = scan(settings, source=_FakeSource([msg]), today=date(2026, 12, 14), auto_apply=True)
    assert [(a.proposal.app_id, a.proposal.proposed_status) for a in res.applied] == [
        (triosys.id, "rejected")
    ]
    assert repo.get(triosys.id).status == "rejected"  # type: ignore[union-attr]
    assert repo.get(cariad.id).status == "applied"  # type: ignore[union-attr]

    # Even if Triosys were absent, CARIAD in "Top jobs looking for your skills" must NEVER match.
    assert best_match([cariad], msg)[0] is None
    assert no_network == []


def test_generic_multiword_company_word_job_id_and_draft_guard(
    tmp_path: Path, no_network: list[str]
) -> None:
    settings = Settings(_env_file=None, TAILRD_DATA_DIR=str(tmp_path / "data"))  # type: ignore[call-arg]
    repo = TrackerRepo(settings.data_dir / "tailrd.db")
    ml_reply = _add(
        repo,
        "Machine Learning Reply",
        "Agentic AI Software Engineer",
        job_id="Machine",
        status="draft",
    )
    _add(repo, "Iterable", "Machine Learning Engineer", status="rejected")
    _add(
        repo,
        "HelloFresh",
        "Senior Machine Learning Product Engineer",
        status="rejected",
    )
    assert ml_reply.id is not None

    unrelated = [
        _msg(
            key="iter-rej",
            folder="trash",
            sender_name="Iterable Hiring Team",
            sender_address="no-reply@iterable.com",
            subject="Following up on your application for the role at Iterable",
            body=(
                "Thank you for applying for the Machine Learning Engineer role at Iterable. "
                "Unfortunately we are unable to move forward at this time. Please do not reply."
            ),
            day=date(2026, 12, 7),
        ),
        _msg(
            key="hf-rcpt",
            folder="trash",
            sender_name="HelloFresh",
            sender_address="no-reply@hellofresh.com",
            subject="Thank you for applying to HelloFresh!",
            body=(
                "Thank you for applying for the Senior Machine Learning Product Engineer role. "
                "Please do not reply to this automated message."
            ),
            day=date(2026, 12, 5),
        ),
        _msg(
            key="li-alert",
            folder="primary",
            sender_name="LinkedIn Job Alerts",
            sender_address="jobalerts-noreply@linkedin.com",
            subject=(
                "Simi Reality Motion Systems Machine Learning Engineer and 39 other jobs "
                "you may be interested in"
            ),
            body="Machine Learning Engineer jobs matching your profile. Please do not reply.",
            day=date(2026, 12, 8),
        ),
    ]
    res = scan(settings, source=_FakeSource(unrelated), today=date(2026, 12, 14))
    assert res.proposals == []
    assert repo.get(ml_reply.id).status == "draft"  # type: ignore[union-attr]

    # A real rejection directly naming "Machine Learning Reply" matches, but a draft->rejected
    # jump waits for review even when auto_apply=True.
    real_rej = _msg(
        key="mlr-rej",
        folder="primary",
        sender_name="Machine Learning Reply Recruiting",
        sender_address="jobs@smartrecruiters.com",
        subject="Your application at Machine Learning Reply",
        body="Unfortunately, we will not be moving forward with your application.",
        day=date(2026, 12, 10),
    )
    res2 = scan(settings, source=_FakeSource([real_rej]), today=date(2026, 12, 14), auto_apply=True)
    assert res2.applied == []
    assert [(p.app_id, p.proposed_status) for p in res2.proposals] == [(ml_reply.id, "rejected")]
    assert repo.get(ml_reply.id).status == "draft"  # type: ignore[union-attr]
    assert no_network == []


def test_next_status_progression() -> None:
    assert next_status("draft", "receipt") == "applied"
    assert next_status("applied", "receipt") is None
    assert next_status("applied", "interview") == "interview"
    assert next_status("interview", "receipt") is None
    assert next_status("interview", "offer") == "offer"
    assert next_status("applied", "rejection") == "rejected"
    assert next_status("offer", "rejection") is None
    assert next_status("rejected", "interview") is None
    assert next_status("withdrawn", "offer") is None


# ---- Read-only IMAP reader ----------------------------------------------------------------------


def _raw_email(
    *,
    sender: str,
    subject: str,
    body: str,
    message_id: str = "<m1@example.com>",
    html: bool = False,
) -> bytes:
    msg = EmailMessage()
    msg["From"] = sender
    msg["To"] = "candidate@gmail.com"
    msg["Subject"] = subject
    msg["Date"] = "Tue, 01 Dec 2026 10:00:00 +0000"
    msg["Message-ID"] = message_id
    if html:
        msg.set_content(f"<html><body><p>{body}</p></body></html>", subtype="html")
    else:
        msg.set_content(body)
    return msg.as_bytes()


class _FakeImap:
    def __init__(
        self, mailboxes: dict[str, list[tuple[str, bytes]]], fail_login: bool = False
    ) -> None:
        self.mailboxes = mailboxes
        self.fail_login = fail_login
        self.selected: list[tuple[str, bool]] = []
        self.searches: list[tuple[str, tuple[str, ...]]] = []
        self.body_fetches: list[str] = []
        self.body_specs: list[str] = []  # the FETCH item list of each body round trip
        self.current = ""
        self.logged_out = False

    def login(self, user: str, password: str) -> tuple[str, Sequence[object]]:
        if self.fail_login:
            raise imaplib.IMAP4.error("AUTHENTICATIONFAILED")
        return "OK", [b"Logged in"]

    def list(self) -> tuple[str, Sequence[object]]:
        return "OK", [
            b'(\\HasNoChildren) "/" "INBOX"',
            b'(\\HasNoChildren \\All) "/" "[Gmail]/All Mail"',
            b'(\\HasNoChildren \\Junk) "/" "[Gmail]/Spam"',
            b'(\\HasNoChildren \\Trash) "/" "[Gmail]/Papierkorb"',
        ]

    def select(
        self, mailbox: str = "INBOX", readonly: bool = False
    ) -> tuple[str, Sequence[object]]:
        name = mailbox.strip('"')
        self.selected.append((name, readonly))
        self.current = name
        return ("OK", [b"1"]) if name in self.mailboxes else ("NO", [b"missing"])

    def uid(self, command: str, *args: str) -> tuple[str, Sequence[object]]:
        entries = self.mailboxes.get(self.current, [])
        if command == "SEARCH":
            self.searches.append((self.current, args))
            return "OK", [" ".join(uid for uid, _ in entries).encode()]
        if command == "FETCH":
            spec, fields = args[0], args[1]
            wanted = set(spec.split(","))
            if "HEADER.FIELDS" not in fields:
                self.body_specs.append(fields)
            out: list[object] = []
            for uid, raw in entries:
                if uid not in wanted:
                    continue
                if "HEADER.FIELDS" in fields:
                    head = raw.split(b"\r\n\r\n", 1)[0] + b"\r\n\r\n"
                    out.append(
                        (f"1 (UID {uid} RFC822.SIZE {len(raw)} BODY[HEADER])".encode(), head)
                    )
                else:
                    self.body_fetches.append(f"{self.current}:{uid}")
                    out.append((f"1 (UID {uid} BODY[])".encode(), raw))
            return "OK", out
        return "NO", []

    def logout(self) -> tuple[str, Sequence[object]]:
        self.logged_out = True
        return "BYE", [b"bye"]


def test_gmail_imap_readonly_localized_folders_and_selective_bodies(no_network: list[str]) -> None:
    fake = _FakeImap(
        {
            "INBOX": [
                (
                    "10",
                    _raw_email(
                        sender="Friends <friend@example.com>",
                        subject="Weekend hike",
                        body="See you Saturday!",
                        message_id="<hike@example.com>",
                    ),
                ),
            ],
            "[Gmail]/Spam": [
                (
                    "20",
                    _raw_email(
                        sender="Acme Recruiting <jobs@acme.com>",
                        subject="Interview invitation",
                        body="We would love to invite you to an interview next week.",
                        message_id="<spam-int@acme.com>",
                        html=True,
                    ),
                ),
            ],
            "[Gmail]/Papierkorb": [
                (
                    "30",
                    _raw_email(
                        sender="Beta HR <hr@beta.de>",
                        subject="Ihre Bewerbung",
                        body="Leider müssen wir Ihnen eine Absage erteilen.",
                        message_id="<trash-rej@beta.de>",
                    ),
                ),
            ],
        }
    )
    src = GmailImapSource("user@gmail.com", "abcd efgh ijkl mnop", connect=lambda: fake)
    assert src.app_password == "abcdefghijklmnop"

    msgs = src.fetch(
        ("primary", "spam", "trash"),
        date(2026, 11, 1),
        relevant=lambda m: "acme" in m.sender_address or "bewerbung" in m.subject.casefold(),
    )
    assert fake.logged_out
    assert all(readonly for _, readonly in fake.selected)
    assert any(box == "INBOX" and "X-GM-RAW" in args for box, args in fake.searches)
    # Irrelevant inbox mail did NOT download its body.
    assert fake.body_fetches == ["[Gmail]/Spam:20", "[Gmail]/Papierkorb:30"]
    by_folder = {m.folder: m for m in msgs}
    assert by_folder["primary"].body == ""
    assert "invite you to an interview" in by_folder["spam"].body
    assert "Absage" in by_folder["trash"].body
    assert no_network == []


def test_gmail_batches_partial_bodies_and_opens_inbox_once(no_network: list[str]) -> None:
    big_offer = EmailMessage()
    big_offer["From"] = "Acme HR <hr@acme.com>"
    big_offer["Subject"] = "Your offer"
    big_offer["Date"] = "Tue, 01 Dec 2026 10:00:00 +0000"
    big_offer["Message-ID"] = "<offer@acme.com>"
    big_offer.set_content("We are pleased to offer you the position.")
    big_offer.add_attachment(
        b"%PDF" + b"0" * 6_000_000, maintype="application", subtype="pdf", filename="offer.pdf"
    )
    inbox = [
        (
            str(n),
            _raw_email(
                sender="Acme HR <hr@acme.com>",
                subject=f"Application update {n}",
                body="Thank you for applying.",
                message_id=f"<u{n}@acme.com>",
            ),
        )
        for n in range(1, 31)
    ]
    inbox.append(("99", big_offer.as_bytes()))
    fake = _FakeImap({"INBOX": inbox})
    src = GmailImapSource("user@gmail.com", "pw", connect=lambda: fake)
    msgs = src.fetch(("primary", "updates"), date(2026, 11, 1), relevant=lambda _m: True)

    # Primary and Updates share INBOX: one SELECT, two category searches.
    assert fake.selected == [("INBOX", True)]
    assert [args[-1] for _, args in fake.searches] == ['"category:primary"', '"category:updates"']
    # 31 bodies in 2 round trips, each asking only for the first bytes (never the attachment).
    assert len(fake.body_specs) == 2
    assert all(spec.startswith("(BODY.PEEK[]<0.") for spec in fake.body_specs)
    # A >5 MB offer email is no longer skipped; the same email in Updates is not read twice.
    assert len(msgs) == 31
    offer = next(m for m in msgs if m.key == "offer@acme.com")
    assert "pleased to offer you" in offer.body
    assert no_network == []


def test_gmail_refused_command_becomes_mail_error(no_network: list[str]) -> None:
    class _Refusing(_FakeImap):
        def uid(self, command: str, *args: str) -> tuple[str, Sequence[object]]:
            raise imaplib.IMAP4.error("SEARCH not allowed")

    fake = _Refusing({"INBOX": []})
    src = GmailImapSource("user@gmail.com", "pw", connect=lambda: fake)
    with pytest.raises(MailError, match="IMAP is enabled"):
        src.fetch(("primary",), date(2026, 11, 1), relevant=lambda _m: True)
    assert fake.logged_out
    assert no_network == []


def test_gmail_imap_auth_error_gives_actionable_message(no_network: list[str]) -> None:
    fake = _FakeImap({}, fail_login=True)
    src = GmailImapSource("user@gmail.com", "wrong", connect=lambda: fake)
    with pytest.raises(MailError, match="app password"):
        src.fetch(("primary",), date(2026, 11, 1), relevant=lambda _m: True)
    assert fake.logged_out
    assert no_network == []


def test_find_mailboxes_and_parsers() -> None:
    fake = _FakeImap({})
    assert find_mailboxes(fake) == {
        "primary": "INBOX",
        "updates": "INBOX",
        "all_mail": "[Gmail]/All Mail",
        "spam": "[Gmail]/Spam",
        "trash": "[Gmail]/Papierkorb",
    }
    raw = _raw_email(
        sender="Acme <hr@acme.com>", subject="Hello", body="Plain text body", message_id=""
    )
    parsed = parse_header(raw, "spam", "42")
    assert parsed.key == "spam:42"
    assert parsed.received is not None and parsed.received.tzinfo == UTC
    assert body_text(raw).strip() == "Plain text body"

    # Emails with "-0000" or missing timezone offsets parse as naive in stdlib; we normalise to UTC.
    naive_raw = raw.replace(b"+0000", b"-0000")
    naive_parsed = parse_header(naive_raw, "primary", "43")
    assert naive_parsed.received is not None and naive_parsed.received.tzinfo == UTC

    # Multipart email with an empty/stub text/plain part falls back to text/html.
    mp = EmailMessage()
    mp["From"] = "No Reply <noreply@ashbyhq.com>"
    mp["Subject"] = "Application received"
    mp.set_content("View in browser")
    mp.add_alternative(
        "<html><body><p>Thank you for applying to arculus! We will review your application.</p></body></html>",
        subtype="html",
    )
    assert "arculus" in body_text(mp.as_bytes())


def test_scan_handles_mixed_naive_and_aware_dates(tmp_path: Path, no_network: list[str]) -> None:
    settings = Settings(_env_file=None, TAILRD_DATA_DIR=str(tmp_path / "data"))  # type: ignore[call-arg]
    repo = TrackerRepo(settings.data_dir / "tailrd.db")
    _add(repo, "Acme", "Engineer", status="applied")
    src = _FakeSource(
        [
            MailMessage(
                key="naive-1",
                folder="primary",
                sender_name="Acme",
                sender_address="hr@acme.com",
                subject="Application received",
                body="Thank you for applying.",
                received=datetime(2026, 12, 1, 9, 0),  # offset-naive
            ),
            MailMessage(
                key="aware-1",
                folder="spam",
                sender_name="Acme",
                sender_address="hr@acme.com",
                subject="Interview invitation",
                body="We invite you to an interview.",
                received=datetime(2026, 12, 2, 10, 0, tzinfo=UTC),  # offset-aware
            ),
        ]
    )
    res = scan(settings, source=src, today=date(2026, 12, 4))
    assert len(res.proposals) == 1 and res.proposals[0].proposed_status == "interview"
    applied = apply_proposals(settings, res.proposals, today=date(2026, 12, 4))
    assert len(applied) == 1 and applied[0].done
    assert no_network == []


# ---- Service + no-table storage + Web UI + Settings + CLI ---------------------------------------


class _FakeSource:
    def __init__(self, messages: list[MailMessage]) -> None:
        self.messages = messages
        self.seen_folders: list[Folder] = []

    def fetch(self, folders: Sequence[Folder], since: date, relevant: object) -> list[MailMessage]:
        self.seen_folders = list(folders)
        return [m for m in self.messages if m.folder in folders]


def test_scan_apply_and_no_mail_table_stored(tmp_path: Path, no_network: list[str]) -> None:
    settings = Settings(_env_file=None, TAILRD_DATA_DIR=str(tmp_path / "data"))  # type: ignore[call-arg]
    db_path = settings.data_dir / "tailrd.db"
    repo = TrackerRepo(db_path)
    acme = _add(repo, "Acme GmbH", "Backend Engineer", status="applied")
    beta = _add(repo, "Beta AG", "Data Engineer", status="applied")
    assert acme.id is not None and beta.id is not None

    src = _FakeSource(
        [
            _msg(
                key="m-spam-int",
                folder="spam",
                sender_name="Acme Recruiting",
                sender_address="jobs@acme.de",
                subject="Interview invitation - Backend Engineer",
                body="We invite you to an interview next Tuesday.",
                day=date(2026, 12, 2),
            ),
            _msg(
                key="m-trash-rej",
                folder="trash",
                sender_name="Beta HR",
                sender_address="careers@beta.de",
                subject="Update on your Data Engineer application",
                body="Unfortunately we will not be moving forward with your application.",
                day=date(2026, 12, 3),
            ),
        ]
    )

    res = scan(settings, source=src, today=date(2026, 12, 4))
    assert res.read == 2 and res.replies == 2
    assert len(res.proposals) == 2
    by_key = {p.key: p for p in res.proposals}
    assert by_key["m-spam-int"].misfiled is True
    assert by_key["m-spam-int"].proposed_status == "interview"
    assert by_key["m-trash-rej"].misfiled is False
    assert by_key["m-trash-rej"].proposed_status == "rejected"

    # Apply both proposals; tracker updates and re-scanning yields zero duplicate proposals.
    applied = apply_proposals(settings, res.proposals, today=date(2026, 12, 4))
    assert len(applied) == 2 and all(a.done for a in applied)

    acme_after = repo.get(acme.id)
    beta_after = repo.get(beta.id)
    assert acme_after is not None and acme_after.status == "interview"
    assert "[Gmail 2026-12-02, Spam]" in acme_after.notes
    assert beta_after is not None and beta_after.status == "rejected"

    res2 = scan(settings, source=src, today=date(2026, 12, 4))
    assert res2.proposals == []

    # Verify no mail_proposals table exists in tailrd.db.
    with connect_tracker_db(db_path) as conn:
        tables = {
            r["name"] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
    assert "mail_proposals" not in tables
    assert no_network == []


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    settings = Settings(_env_file=None, TAILRD_DATA_DIR=str(tmp_path / "data"))  # type: ignore[call-arg]
    app = create_app(settings)
    app.state.env_path = tmp_path / ".env"
    with TestClient(app, follow_redirects=True) as c:
        c.headers["x-tailrd-token"] = c.app.state.token  # type: ignore[attr-defined]
        yield c


def test_mail_web_ui_scan_apply_and_dismiss(
    client: TestClient, tmp_path: Path, no_network: list[str]
) -> None:
    repo = TrackerRepo(tmp_path / "data" / "tailrd.db")
    acme = _add(repo, "Acme", "AI Engineer", status="applied")
    beta = _add(repo, "Beta", "ML Engineer", status="applied")
    assert acme.id is not None and beta.id is not None

    # Tracker page links to Check Gmail.
    assert "/tracker/mail" in client.get("/tracker").text
    # Unconfigured prompt before credentials / source.
    assert "Gmail is not connected yet" in client.get("/tracker/mail").text

    # Inject fake mail source and scan.
    client.app.state.mail_source = _FakeSource(  # type: ignore[attr-defined]
        [
            _msg(
                key="ui-1",
                folder="spam",
                sender_name="Acme HR",
                sender_address="hr@acme.com",
                subject="Interview invitation for AI Engineer",
                body="We invite you to an interview.",
                day=date(2026, 12, 2),
            ),
            _msg(
                key="ui-2",
                folder="primary",
                sender_name="Beta Careers",
                sender_address="jobs@beta.com",
                subject="Your ML Engineer application",
                body="We regret to inform you that we decided to move forward with other candidates.",
                day=date(2026, 12, 3),
            ),
        ]
    )
    scanned = client.post(
        "/tracker/mail/scan",
        data={"days": "30", "folders": ["primary", "spam", "trash"]},
    )
    assert scanned.status_code == 200
    assert "Check your Spam or Trash folder" in scanned.text
    assert "Acme" in scanned.text and "Beta" in scanned.text
    assert "Check Gmail (2)" in client.get("/tracker").text
    assert "Replies not matched" not in scanned.text

    # Apply Acme, dismiss Beta.
    applied = client.post("/tracker/mail/decide", data={"keys": ["ui-1"], "decision": "apply"})
    assert applied.status_code == 200 and "Updated 1 application" in applied.text
    assert repo.get(acme.id).status == "interview"  # type: ignore[union-attr]

    dismissed = client.post("/tracker/mail/decide", data={"keys": ["ui-2"], "decision": "dismiss"})
    assert dismissed.status_code == 200 and "Dismissed 1 proposed update" in dismissed.text
    assert repo.get(beta.id).status == "applied"  # type: ignore[union-attr]
    assert no_network == []


def test_mail_auto_apply_status_override_and_rescan(
    client: TestClient, tmp_path: Path, no_network: list[str]
) -> None:
    repo = TrackerRepo(tmp_path / "data" / "tailrd.db")
    acme = _add(repo, "Acme", "AI Engineer", status="applied")
    beta = _add(repo, "Beta", "Backend Engineer", status="applied")
    gamma1 = _add(repo, "Gamma", "Frontend Engineer", status="applied")
    gamma2 = _add(repo, "Gamma", "Mobile Engineer", status="applied")
    assert acme.id and beta.id and gamma1.id and gamma2.id

    client.app.state.mail_source = _FakeSource(  # type: ignore[attr-defined]
        [
            _msg(
                key="auto-int",
                folder="primary",
                sender_name="Acme Recruiting",
                sender_address="hr@acme.com",
                subject="Interview invitation - AI Engineer",
                body="We invite you to an interview next week.",
                day=date(2026, 12, 2),
            ),
            _msg(
                key="auto-rej",
                folder="spam",
                sender_name="Beta Careers",
                sender_address="jobs@beta.com",
                subject="Your Backend Engineer application",
                body="Unfortunately, we are not able to invite you to a first interview.",
                day=date(2026, 12, 3),
            ),
            _msg(
                key="ambig-1",
                folder="primary",
                sender_name="Gamma HR",
                sender_address="hr@gamma.com",
                subject="Update on your application",
                body="We invite you to an interview.",
                day=date(2026, 12, 3),
            ),
        ]
    )

    # Scan with auto_apply=1 updates Acme (interview) and Beta (rejected) immediately,
    # while Gamma stays pending because two open roles match equally.
    res = client.post(
        "/tracker/mail/scan",
        data={"days": "30", "folders": ["primary", "spam", "trash"], "auto_apply": "1"},
    )
    assert res.status_code == 200
    assert "Updated 2 applications in Applications tracker" in res.text
    assert "Recently updated" not in res.text
    assert repo.get(acme.id).status == "interview"  # type: ignore[union-attr]
    assert repo.get(beta.id).status == "rejected"  # type: ignore[union-attr]
    assert repo.get(gamma1.id).status == "applied"  # type: ignore[union-attr]
    assert repo.get(gamma2.id).status == "applied"  # type: ignore[union-attr]

    # Pending review allows overriding the status dropdown before applying.
    applied = client.post(
        "/tracker/mail/decide",
        data={"keys": ["ambig-1"], "decision": "apply", "status:ambig-1": "rejected"},
    )
    assert applied.status_code == 200 and "Updated 1 application" in applied.text
    assert {repo.get(gamma1.id).status, repo.get(gamma2.id).status} == {"applied", "rejected"}  # type: ignore[union-attr]

    # A subsequent scan can move an earlier interview application to rejected cleanly.
    client.app.state.mail_source = _FakeSource(  # type: ignore[attr-defined]
        [
            _msg(
                key="auto-int-followup",
                folder="primary",
                sender_name="Acme Recruiting",
                sender_address="hr@acme.com",
                subject="Update on AI Engineer",
                body="Unfortunately, we are not moving forward with your application.",
                day=date(2026, 12, 4),
            )
        ]
    )
    rescanned = client.post(
        "/tracker/mail/scan",
        data={"days": "30", "folders": ["primary"], "auto_apply": "1"},
    )
    assert rescanned.status_code == 200
    assert repo.get(acme.id).status == "rejected"  # type: ignore[union-attr]
    assert no_network == []


def test_mail_web_ui_lists_replies_without_application(
    client: TestClient, tmp_path: Path, no_network: list[str]
) -> None:
    repo = TrackerRepo(tmp_path / "data" / "tailrd.db")
    _add(repo, "Acme", "AI Engineer", status="applied")
    client.app.state.mail_source = _FakeSource(  # type: ignore[attr-defined]
        [
            _msg(
                key="orphan-1",
                sender_name="Zeta Careers",
                sender_address="jobs@zeta-robotics.io",
                subject="Interview invitation - Robotics Engineer",
                body="We would like to invite you to an interview next week.",
            )
        ]
    )
    page = client.post("/tracker/mail/scan", data={"days": "30", "folders": ["primary"]})
    assert page.status_code == 200
    assert "1 employer reply matched no tracked application" in page.text
    assert "Replies not matched to an application (1)" in page.text
    assert "Interview invitation - Robotics Engineer" in page.text
    assert no_network == []


def test_settings_saves_gmail_without_echoing_password(
    client: TestClient, tmp_path: Path, no_network: list[str]
) -> None:
    secret = "abcd efgh ijkl mnop"
    saved = client.post(
        "/settings",
        data={
            "provider": "ollama",
            "gmail_section": "1",
            "gmail_address": "me@gmail.com",
            "gmail_app_password": secret,
            "mail_scan_days": "45",
            "mail_folders": ["primary", "spam"],
        },
    )
    assert saved.status_code == 200
    assert "me@gmail.com" in saved.text
    assert "abcdefghijklmnop" not in saved.text
    assert secret not in saved.text
    env_text = (tmp_path / ".env").read_text(encoding="utf-8")
    assert "TAILRD_GMAIL_ADDRESS=me@gmail.com" in env_text
    assert "TAILRD_GMAIL_APP_PASSWORD=abcdefghijklmnop" in env_text
    assert "TAILRD_MAIL_SCAN_DAYS=45" in env_text
    assert "TAILRD_MAIL_FOLDERS=primary,spam" in env_text

    # Folders render in canonical order (Primary, Updates, Spam, Trash, All Mail) with presets.
    settings_html = client.get("/settings").text
    positions = [
        settings_html.index(f'value="{f}"')
        for f in ("primary", "updates", "spam", "trash", "all_mail")
    ]
    assert positions == sorted(positions)
    assert "Recommended" in settings_html and "Include archive" in settings_html

    mail_html = client.get("/tracker/mail").text
    mail_positions = [
        mail_html.index(f'value="{f}"') for f in ("primary", "updates", "spam", "trash", "all_mail")
    ]
    assert mail_positions == sorted(mail_positions)

    # Saving defaults directly from /tracker/mail updates .env and active settings cleanly.
    saved_defaults = client.post(
        "/tracker/mail/defaults",
        data={"days": "10", "folders": ["trash", "updates", "primary", "spam"]},
    )
    assert saved_defaults.status_code == 200
    assert "Saved default Gmail scan settings" in saved_defaults.text
    env_after = (tmp_path / ".env").read_text(encoding="utf-8")
    assert "TAILRD_MAIL_SCAN_DAYS=10" in env_after
    assert "TAILRD_MAIL_FOLDERS=primary,updates,spam,trash" in env_after

    # Settings validator normalizes folder order cleanly and defaults to 10 days / all except All Mail.
    defaults = Settings(_env_file=None)  # type: ignore[call-arg]
    assert defaults.mail_scan_days == 10
    assert defaults.mail_folders == "primary,updates,spam,trash"
    reordered = Settings(_env_file=None, TAILRD_MAIL_FOLDERS="trash,all_mail,primary")  # type: ignore[call-arg]
    assert reordered.mail_folders == "primary,trash,all_mail"

    # Doctor reports Gmail configured without exposing the full address or password.
    checks = {c.name: c for c in run_checks(client.app.state.settings)}  # type: ignore[attr-defined]
    assert "Gmail sync" in checks and checks["Gmail sync"].ok
    assert "@gmail.com" in checks["Gmail sync"].message
    assert "me@gmail.com" not in checks["Gmail sync"].message
    assert "abcdefghijklmnop" not in checks["Gmail sync"].message
    assert no_network == []


def test_cli_scan_mail_review_and_apply(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, no_network: list[str]
) -> None:
    monkeypatch.setenv("TAILRD_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("TAILRD_LLM_PROVIDER", "fake")
    get_settings.cache_clear()
    try:
        repo = TrackerRepo(tmp_path / "data" / "tailrd.db")
        app = _add(repo, "Acme", "Developer", status="applied")
        assert app.id is not None

        fake_src = _FakeSource(
            [
                _msg(
                    key="cli-1",
                    folder="spam",
                    sender_name="Acme",
                    sender_address="hr@acme.com",
                    subject="Interview invitation",
                    body="We invite you to an interview for the Developer position.",
                )
            ]
        )
        monkeypatch.setattr("tailrd.mail.service.source_for", lambda _s: fake_src)

        review = runner.invoke(cli_app, ["tracker", "scan-mail", "--folders", "primary,spam"])
        assert review.exit_code == 0
        assert "[Spam!]" in review.output
        assert "WARNING: Interview invitation found in Spam folder!" in review.output
        assert "No statuses changed yet" in review.output
        assert repo.get(app.id).status == "applied"  # type: ignore[union-attr]

        applied = runner.invoke(cli_app, ["tracker", "scan-mail", "--apply"])
        assert applied.exit_code == 0
        assert "Applied 1 update(s)." in applied.output
        assert repo.get(app.id).status == "interview"  # type: ignore[union-attr]
    finally:
        get_settings.cache_clear()
    assert no_network == []


def test_email_about_another_job_at_the_company_only_asks(tmp_path: Path) -> None:
    settings = Settings(_env_file=None, TAILRD_DATA_DIR=str(tmp_path / "data"))  # type: ignore[call-arg]
    repo = TrackerRepo(settings.data_dir / "tailrd.db")
    app = _add(repo, "Wolt", "Senior Software Engineer")
    no = "Unfortunately we will not be moving forward with your application"
    courier = _msg(key="c", sender_name="Wolt", sender_address="hr@wolt.com",
                   subject="Your courier application", body=f"{no} as a courier. Our software helps.")  # fmt: skip
    invite = _msg(key="i", sender_name="Wolt", sender_address="hr@wolt.com", subject="Interview",
                  body="We invite you to an interview for the Software Engineer position.",
                  day=date(2026, 12, 2))  # fmt: skip

    def run(*mails: MailMessage) -> tuple[list[str], list[tuple[str, bool]]]:
        res = scan(
            settings, source=_FakeSource(list(mails)), today=date(2026, 12, 5), auto_apply=True
        )
        applied = [a.proposal.proposed_status for a in res.applied]
        return applied, [(p.proposed_status, p.check_first) for p in res.proposals]

    assert run(courier) == ([], [("rejected", True)])
    assert repo.get(app.id).status == "applied"  # type: ignore[arg-type,union-attr]
    # The wrong rejection does not hide the real invitation that came after it.
    assert run(courier, invite) == (["interview"], [("rejected", True)])
    assert repo.get(app.id).status == "interview"  # type: ignore[arg-type,union-attr]
