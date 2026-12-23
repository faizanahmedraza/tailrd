"""Own Gmail and upload folder per profile, and sessions fixed to one profile (TAILRD_PROFILE)."""

from __future__ import annotations

from datetime import UTC, date, datetime
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr
from typer.testing import CliRunner

from tailrd.api.main import create_app
from tailrd.cli import app as cli_app
from tailrd.config import Settings
from tailrd.errors import MailError, ProfileValidationError
from tailrd.essays.service import list_sheets
from tailrd.essays.store import AnswerSheet, AnswerSheetStore, SavedAnswer
from tailrd.jd.drafts import DraftRecord, DraftStore
from tailrd.mail.accounts import delete_with_account
from tailrd.mail.models import MailMessage
from tailrd.mail.service import apply_proposals, scan, source_for
from tailrd.mcp_server import service
from tailrd.mcp_server.service import McpContext
from tailrd.models.application import Application
from tailrd.models.jd import JobDescription
from tailrd.models.profile import Contact, Profile
from tailrd.pipeline import default_options, run_setup
from tailrd.profile.documents import default_stage_dir
from tailrd.profile.registry import ProfileRegistry
from tailrd.profile.store import ProfileStore
from tailrd.render.context import Assets
from tailrd.render.engine import TemplateRegistry
from tailrd.tracker.repo import TrackerRepo
from tailrd.tracker.shared import blocked_reason, job_of

MAIN = ("main@gmail.com", "mainpassword")
OWN = ("own@gmail.com", "ownpassword")


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    registry = ProfileRegistry(tmp_path / "data")
    for name in ("Second", "Third"):
        registry.create(name)
    return Settings(
        data_dir=tmp_path / "data",
        output_dir=tmp_path / "output",
        gmail_address=MAIN[0],
        gmail_app_password=SecretStr(MAIN[1]),
        gmail_accounts=SecretStr(f"second:{OWN[0]}:{OWN[1]}"),
    )


def _client(app: FastAPI) -> TestClient:
    return TestClient(app, headers={"x-tailrd-token": app.state.token})


def _app(repo: TrackerRepo, company: str) -> int:
    made = repo.add(Application(company=company, role="Dev", job_id="r", jd_hash=company))
    assert made.id is not None
    return made.id


def test_each_profile_reads_only_its_own_mail(settings: Settings) -> None:
    registry = ProfileRegistry(settings.data_dir)
    registry.switch("third", separate=False)
    assert settings.gmail_account == MAIN  # shared by all until a complete switch
    registry.switch("default", separate=True)
    assert settings.gmail_account == MAIN
    registry.switch("second")
    assert settings.gmail_account == OWN
    registry.switch("third")
    assert not settings.gmail_configured
    with pytest.raises(MailError, match="no Gmail account of its own"):
        source_for(settings)


def test_settings_page_saves_gmail_for_the_active_profile_only(
    settings: Settings, tmp_path: Path
) -> None:
    app = create_app(settings)
    app.state.env_path = tmp_path / "settings.env"
    client = _client(app)
    registry = ProfileRegistry(settings.data_dir)
    registry.switch("third", separate=True)
    page = client.get("/settings").text
    assert MAIN[0] not in page
    assert OWN[0] not in page
    form = {
        "provider": "ollama",
        "gmail_section": "third",
        "gmail_address": "third@gmail.com",
        "gmail_app_password": "abcd efgh",
    }
    assert client.post("/settings", data=form).status_code == 200
    assert settings.gmail_account == ("third@gmail.com", "abcdefgh")
    registry.switch("second")
    assert settings.gmail_account == OWN
    registry.switch("default")
    assert settings.gmail_account == MAIN
    # a page opened before the switch must not save into the profile that is active now
    before = app.state.env_path.read_text(encoding="utf-8")
    assert client.post("/settings", data=form).status_code >= 400
    assert app.state.env_path.read_text(encoding="utf-8") == before


def test_mail_found_for_one_profile_is_gone_after_a_complete_switch(settings: Settings) -> None:
    app = create_app(settings)
    client = _client(app)
    app.state.mail_unmatched = ["a reply"]
    ProfileRegistry(settings.data_dir).switch("second", separate=True)
    client.get("/tracker/mail")
    assert app.state.mail_unmatched == []


def test_deleting_a_profile_removes_its_account(settings: Settings, tmp_path: Path) -> None:
    env = tmp_path / "settings.env"
    registry = ProfileRegistry(settings.data_dir)
    registry.switch("third", separate=True)
    delete_with_account(settings, env, "second")
    assert settings.own_gmail_accounts == {}
    assert OWN[1] not in env.read_text(encoding="utf-8")
    delete_with_account(settings, env, "default")  # "third" becomes the first profile
    assert settings.gmail_account == ("", "")


def test_next_first_profile_keeps_its_own_account(settings: Settings, tmp_path: Path) -> None:
    ProfileRegistry(settings.data_dir).switch("second", separate=True)
    delete_with_account(settings, tmp_path / "settings.env", "default")
    assert settings.gmail_account == OWN


def test_upload_folder_per_profile(settings: Settings) -> None:
    registry = ProfileRegistry(settings.data_dir)
    registry.switch("second", separate=False)
    shared = default_stage_dir(registry.own_id)
    registry.switch("second", separate=True)
    own = default_stage_dir(registry.own_id)
    assert (shared.name, own.name) == ("upload", "upload-second")
    assert own.parent == shared.parent


def test_fixed_session_leaves_the_others_alone(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    registry = ProfileRegistry(settings.data_dir)
    index = registry.path.read_bytes()
    monkeypatch.setenv("TAILRD_PROFILE", "second")
    assert (registry.active_id, registry.separate) == ("second", True)
    assert settings.profile_dir.name == "second"
    for change in (
        lambda: registry.switch("third"),
        lambda: registry.switch("second", separate=False),
        lambda: registry.create("Fourth"),
        lambda: registry.rename("third", "New"),
        lambda: registry.delete("third"),
    ):
        with pytest.raises(ProfileValidationError, match="fixed to the profile"):
            change()
    assert registry.switch("second", separate=True).id == "second"
    monkeypatch.setenv("TAILRD_PROFILE", "missing")
    with pytest.raises(ProfileValidationError, match="no such profile"):
        _ = settings.profile_dir
    monkeypatch.delenv("TAILRD_PROFILE")
    assert (registry.active_id, registry.separate) == ("default", False)
    assert registry.path.read_bytes() == index


def test_fixed_session_cannot_reach_another_profiles_job(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = TrackerRepo(settings.data_dir / "tailrd.db")
    drafts = DraftStore(settings.data_dir / "drafts")
    other = _app(repo, "Acme")
    drafts.save(
        DraftRecord(
            id="draft-1",
            source="rules",
            result_jd=JobDescription(company="Acme", role_title="Dev", job_id="r", raw_text="x"),
        )
    )
    monkeypatch.setenv("TAILRD_PROFILE", "second")
    own = _app(repo, "Bolt")
    assert [a.id for a in repo.list_all()] == [own]
    assert repo.get(other) is None
    assert repo.set_status(other, "applied", date(2026, 12, 22)) is None
    repo.set_details(other, salary="1")
    assert not repo.delete(other)
    assert drafts.load("draft-1") is None
    monkeypatch.delenv("TAILRD_PROFILE")
    kept = repo.get(other)
    assert kept is not None
    assert (kept.status, kept.salary) == ("draft", "")
    assert drafts.load("draft-1") is not None


def test_mcp_and_cli_in_a_fixed_session(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctx = McpContext(settings)
    monkeypatch.setenv("TAILRD_PROFILE", "second")
    monkeypatch.setenv("TAILRD_DATA_DIR", str(settings.data_dir))
    assert [(p.id, p.active) for p in service.list_profiles(ctx)] == [("second", True)]
    with pytest.raises(ProfileValidationError, match="fixed to the profile"):
        service.use_profile(ctx, "third", "complete")
    out = CliRunner().invoke(cli_app, ["profile", "use", "third"])
    assert out.exit_code != 0
    assert "fixed to the profile" in out.output
    assert "third" not in CliRunner().invoke(cli_app, ["profile", "list"]).output


def test_the_web_page_is_never_fixed(settings: Settings, monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[str] = []
    monkeypatch.setenv("TAILRD_PROFILE", "second")
    monkeypatch.setenv("TAILRD_DATA_DIR", str(settings.data_dir))
    monkeypatch.setattr(
        "uvicorn.run",
        lambda *a, **k: seen.append(ProfileRegistry(settings.data_dir).active_id),
    )
    assert CliRunner().invoke(cli_app, ["serve"]).exit_code == 0
    assert seen == ["default"]


class _Mailbox:
    def __init__(self, *messages: MailMessage) -> None:
        self.messages = list(messages)

    def fetch(self, folders: object, since: object, relevant: object = None) -> list[MailMessage]:
        return self.messages


def _rejection(company: str) -> MailMessage:
    return MailMessage(
        key=company,
        folder="primary",
        sender_name=f"{company} Recruiting",
        sender_address=f"jobs@{company.lower()}.com",
        subject=f"Your application at {company} as Python Developer",
        body="Unfortunately we will not be moving forward with your application.",
        received=datetime(2026, 12, 20, 10, tzinfo=UTC),
    )


def test_two_profiles_on_one_mailbox(settings: Settings, tmp_path: Path) -> None:
    settings.gmail_accounts = SecretStr(f"second:{MAIN[0]}:{MAIN[1]}")
    registry = ProfileRegistry(settings.data_dir)
    repo = TrackerRepo(settings.data_dir / "tailrd.db")

    def applied(company: str) -> int:
        app = Application(
            company=company,
            role="Python Developer",
            job_id="r",
            jd_hash=company,
            status="applied",
            applied_on=date(2026, 12, 10),
        )
        made = repo.add(app).id
        assert made is not None
        return made

    registry.switch("default", separate=True)
    siemens, same_in_first = applied("Siemens"), applied("Acme")
    registry.switch("second")
    bosch, same_in_second = applied("Bosch"), applied("Acme")
    box = _Mailbox(_rejection("Siemens"), _rejection("Bosch"), _rejection("Acme"))

    result = scan(settings, source=box, today=date(2026, 12, 21), auto_apply=True)
    assert [a.proposal.app_id for a in result.applied] == [bosch]
    assert [(p.app_id, p.other_profile) for p in result.proposals] == [
        (same_in_second, "My profile")
    ]
    assert [(u.sender, u.profile) for u in result.unmatched] == [
        ("Siemens Recruiting", "My profile")
    ]
    registry.switch("default")
    kept = [repo.get(i) for i in (siemens, same_in_first)]
    assert [a.status for a in kept if a] == ["applied", "applied"]

    app = create_app(settings)
    app.state.mail_source = box
    registry.switch("second")
    client = _client(app)
    page = client.post("/tracker/mail/scan", data={"days": "30"}).text
    assert "Check first:" in page
    assert "Belongs to your profile" in page
    assert " checked aria-label" not in page

    # recorded in the first profile: the email is used up, no longer offered in the second
    registry.switch("default")
    mine = scan(settings, source=box, today=date(2026, 12, 21)).proposals
    apply_proposals(settings, [p for p in mine if p.app_id == same_in_first])
    registry.switch("second")
    assert scan(settings, source=box, today=date(2026, 12, 21)).proposals == []


def test_profile_only_work_stays_with_the_profile_that_did_it(settings: Settings) -> None:
    registry = ProfileRegistry(settings.data_dir)
    repo = TrackerRepo(settings.data_dir / "tailrd.db")
    drafts = DraftStore(settings.data_dir / "drafts")
    registry.switch("second", separate=False)
    made = _app(repo, "Acme")
    jd = JobDescription(company="Acme", role_title="Dev", job_id="r", raw_text="x")
    drafts.save(DraftRecord(id="draft-1", source="rules", result_jd=jd))
    folder = settings.output_dir / "Acme" / "Dev"
    folder.mkdir(parents=True)
    repo.update(made, run_dir=str(folder))
    AnswerSheetStore(folder).save(
        AnswerSheet(application_id=made, answers=[SavedAnswer(id="a", question="Why?", text="x")])
    )

    def seen() -> tuple[int, int, int]:
        return len(repo.list_all()), len(drafts.list_all()), len(list_sheets(settings))

    registry.switch("default", separate=True)
    assert seen() == (0, 0, 0)
    registry.switch("second")
    assert seen() == (1, 1, 1)
    registry.switch("default", separate=False)
    assert seen() == (1, 1, 1)


def test_one_application_per_job_on_a_shared_mailbox(settings: Settings) -> None:
    settings.gmail_accounts = SecretStr(f"second:{MAIN[0]}:{MAIN[1]}")
    registry = ProfileRegistry(settings.data_dir)
    repo = TrackerRepo(settings.data_dir / "tailrd.db")
    jd = JobDescription(company="Acme GmbH", role_title="Dev (m/w/d)", job_id="r", raw_text="x")
    today = date(2026, 12, 22)

    options = default_options(Profile(), jd, TemplateRegistry(), Assets(), today)

    def allowed() -> bool:
        return blocked_reason(settings, job_of(jd)) == ""

    registry.switch("default", separate=True)
    first = _app(repo, "Acme")
    registry.switch("second")
    assert allowed()  # only a draft over there
    repo.set_status(first, "applied", today)
    assert "My profile" in blocked_reason(settings, job_of(jd))
    with pytest.raises(ProfileValidationError, match="already applied"):
        run_setup(settings, Profile(), jd, options, None)
    second = _app(repo, "Acme")
    ctx = McpContext(settings)
    with pytest.raises(ProfileValidationError, match="already applied"):
        service.tracker_set_status(ctx, second, "applied")
    page = _client(create_app(settings)).post(f"/tracker/{second}", data={"status": "applied"})
    assert "already applied for this job" in page.text
    kept = repo.get(second)
    assert kept is not None
    assert kept.status == "draft"

    # a different reference number is a different opening
    registry.switch("default")
    opening = {"company": "Acme", "role": "Dev", "jd_hash": "other"}
    repo.add(Application(**opening, job_id="REQ-1000", status="applied"))
    registry.switch("second")
    repo.update(first, status="withdrawn")
    assert (
        blocked_reason(settings, Application(**opening | {"jd_hash": "new"}, job_id="REQ-5521"))
        == ""
    )
    assert blocked_reason(settings, Application(**opening, job_id="REQ-1000")) != ""

    for extra in repo.list_all(every_profile=True):
        if extra.job_id == "REQ-1000" and extra.id is not None:
            repo.delete(extra.id)

    # withdrawn in the first profile: the second may apply, the first is locked from then on
    assert allowed()
    service.tracker_set_status(ctx, second, "applied")
    registry.switch("default")
    assert not allowed()
    with pytest.raises(ProfileValidationError, match="locked here"):
        service.tracker_set_status(ctx, first, "applied")
    repo.update(second, status="withdrawn")
    assert "locked here" in blocked_reason(settings, job_of(jd))

    # profiles with their own mailbox are not limited, one contact email counts as one mailbox
    registry.switch("third")
    repo.update(second, status="rejected")
    assert allowed()
    for profile_id in ("second", "third"):
        profile = Profile(contact=Contact(email="same@example.com"))
        ProfileStore(registry.dir_of(profile_id)).save(profile)
    assert not allowed()
    registry.switch("third", separate=False)
    assert allowed()  # one shared tracker: the usual duplicate warning applies there
