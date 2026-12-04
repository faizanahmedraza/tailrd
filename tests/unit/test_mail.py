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
            "Ihre Bewerbung als Software Engineer",
            "Vielen Dank für Ihre Bewerbung. Leider müssen wir Ihnen mitteilen, dass wir Ihre Bewerbung nicht weiter berücksichtigen können.",
            "rejection",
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
        self.current = ""
        self.logged_out = False

    def login(self, user: str, password: str) -> tuple[str, Sequence[object]]:
        if self.fail_login:
            raise imaplib.IMAP4.error("AUTHENTICATIONFAILED")
        return "OK", [b"Logged in"]

    def list(self) -> tuple[str, Sequence[object]]:
        return "OK", [
            b'(\\HasNoChildren) "/" "INBOX"',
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
                    body="We invite you to an interview.",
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
