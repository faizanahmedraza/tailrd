import csv
import io
import sqlite3
from collections.abc import Iterator
from datetime import UTC, date, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from helpers import make_pdf
from tailrd.api.main import create_app
from tailrd.cli import app as cli_app
from tailrd.config import Settings, get_settings
from tailrd.errors import OutputPathError, ProfileValidationError
from tailrd.models.application import Application
from tailrd.tracker.compare import DiffLine, cv_lines, diff_lines
from tailrd.tracker.export import from_csv, to_csv
from tailrd.tracker.repo import TrackerRepo

runner = CliRunner()
TODAY = date(2026, 11, 10)


def _add(repo: TrackerRepo, company: str, run_dir: str = "") -> Application:
    return repo.add(
        Application(
            company=company, role="Dev", job_id=company[:2], jd_hash=company, run_dir=run_dir
        )
    )


def _run_with_cv(out: Path, name: str, lines: list[str], suffix: str = "") -> str:
    folder = out / name / "J1_20261110-100000"
    folder.mkdir(parents=True)
    (folder / f"CV_{name}_J1{suffix}.pdf").write_bytes(make_pdf(lines))
    return str(folder)


def test_applying_plans_a_follow_up_a_week_later_and_it_becomes_due(tmp_path: Path) -> None:
    repo = TrackerRepo(tmp_path / "t.db")
    a = _add(repo, "Acme")
    assert a.id is not None
    done = repo.set_status(a.id, "applied", TODAY)
    assert done is not None and done.follow_up_on == date(2026, 11, 17)
    assert repo.due(date(2026, 11, 16)) == []
    assert [x.company for x in repo.due(date(2026, 11, 17))] == ["Acme"]
    custom = repo.set_status(a.id, "interview", TODAY, follow_up_on=date(2026, 12, 1))
    assert custom is not None and custom.follow_up_on == date(2026, 12, 1)
    repo.set_status(a.id, "rejected", TODAY)
    assert repo.due(date(2027, 1, 1)) == []  # closed applications are not chased


def test_old_database_without_follow_up_column_is_upgraded(tmp_path: Path) -> None:
    path = tmp_path / "old.db"
    conn = sqlite3.connect(path)
    conn.executescript(
        "CREATE TABLE applications (id INTEGER PRIMARY KEY AUTOINCREMENT, company TEXT NOT NULL,"
        " role TEXT NOT NULL, job_id TEXT NOT NULL, jd_hash TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'draft',"
        " applied_on TEXT, notes TEXT NOT NULL DEFAULT '', run_dir TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL);"
        "INSERT INTO applications (company, role, job_id, jd_hash, created_at) VALUES ('Old', 'Dev', 'x', 'h', '2026-01-01T00:00:00');"
    )
    conn.commit()
    conn.close()
    rows = TrackerRepo(path).list_all()
    assert [r.company for r in rows] == ["Old"] and rows[0].follow_up_on is None
    # updated_at is added and starts at the creation time.
    assert rows[0].updated_at == datetime(2026, 1, 1)


def test_every_change_moves_updated_at(tmp_path: Path) -> None:
    repo = TrackerRepo(tmp_path / "t.db")
    made = datetime(2026, 1, 1, tzinfo=UTC)
    app = repo.add(
        Application(company="Acme", role="Dev", job_id="A1", jd_hash="h", created_at=made)
    )
    assert app.id is not None
    stored = repo.get(app.id)
    assert stored is not None and stored.updated_at == made  # new: changed when created
    for change in (
        lambda: repo.set_status(app.id, "applied", TODAY),  # type: ignore[arg-type]
        lambda: repo.update(app.id, notes="called back"),  # type: ignore[arg-type]
        lambda: repo.update(app.id, follow_up_on=TODAY),  # type: ignore[arg-type]
        lambda: repo.update(app.id, run_dir="out/acme"),  # type: ignore[arg-type]
    ):
        before = repo.get(app.id).last_changed  # type: ignore[union-attr]
        change()
        after = repo.get(app.id)
        assert after is not None and after.last_changed > before
        assert after.created_at == made
    # Nothing to change: no write, no new time.
    before = repo.get(app.id).last_changed  # type: ignore[union-attr]
    repo.update(app.id)
    assert repo.get(app.id).last_changed == before  # type: ignore[union-attr]


def test_tracker_records_applied_at_and_renders_local_times(tmp_path: Path) -> None:
    from fastapi.testclient import TestClient

    from tailrd.api.main import create_app
    from tailrd.config import Settings

    settings = Settings(_env_file=None, TAILRD_DATA_DIR=str(tmp_path / "data"))  # type: ignore[call-arg]
    repo = TrackerRepo(settings.data_dir / "tailrd.db")
    with_time = repo.add(Application(company="Acme", role="Dev", job_id="A1", jd_hash="h1"))
    legacy = repo.add(
        Application(
            company="Beta",
            role="Ops",
            job_id="B1",
            jd_hash="h2",
            status="applied",
            applied_on=date(2026, 12, 1),
        )
    )
    assert with_time.id is not None and legacy.id is not None
    applied_moment = datetime(2026, 12, 5, 14, 30, tzinfo=UTC)
    updated = repo.set_status(with_time.id, "applied", date(2026, 12, 5), applied_at=applied_moment)
    assert updated is not None and updated.applied_at == applied_moment

    with TestClient(create_app(settings)) as client:
        page = client.get("/tracker").text
    assert 'data-label="Applied"><time datetime="' in page
    assert 'data-label="Updated"><time datetime="' in page
    assert page.count('data-local-time="datetime"') >= 4
    assert '<span class="dt-date">1 Dec 2026</span>' in page
    assert '<span class="dt-date">5 Dec 2026</span>' in page


def test_csv_round_trips_and_blocks_formulas() -> None:
    rows = [
        Application(
            id=1, company='Acme, "Inc"', role="=HYPERLINK(1)", job_id="A1", jd_hash="h",
            notes="line1\nline2", applied_on=TODAY,
        ),
        Application(id=2, company="Beta", role="Ops", job_id="B1", jd_hash="g", notes="@cmd"),
    ]  # fmt: skip
    parsed = list(csv.DictReader(io.StringIO(to_csv(rows))))
    assert [r["id"] for r in parsed] == ["1", "2"]
    assert parsed[0]["company"] == 'Acme, "Inc"' and parsed[0]["notes"] == "line1\nline2"
    assert parsed[0]["role"] == "'=HYPERLINK(1)" and parsed[1]["notes"] == "'@cmd"
    assert parsed[0]["applied_on"] == "2026-11-10" and parsed[1]["applied_on"] == ""
    assert list(parsed[0]) == [
        "id",
        "company",
        "role",
        "job_id",
        "status",
        "applied_on",
        "follow_up_on",
        "notes",
        "created_at",
        "updated_at",
        "job_url",
        "source",
        "salary",
        "files_sent",
        "cv_version",
    ]


def test_diff_marks_added_and_removed_lines() -> None:
    diff = diff_lines(["Name", "Python", "Java"], ["Name", "Python", "Go", "Rust"])
    assert diff == [
        DiffLine("same", "Name"), DiffLine("same", "Python"),
        DiffLine("removed", "Java"), DiffLine("added", "Go"), DiffLine("added", "Rust"),
    ]  # fmt: skip
    assert all(d.kind == "same" for d in diff_lines(["a"], ["a"]))


def test_cv_lines_pick_language_and_stay_inside_output(tmp_path: Path) -> None:
    out = tmp_path / "out"
    both = out / "Acme" / "J1_1"
    both.mkdir(parents=True)
    (both / "CV_x_DE.pdf").write_bytes(make_pdf(["Lebenslauf"]))
    (both / "CV_x_EN.pdf").write_bytes(make_pdf(["Resume"]))
    assert cv_lines(out, str(both), "en") == ["Resume"]
    assert cv_lines(out, str(both), "de") == ["Lebenslauf"]
    with pytest.raises(ProfileValidationError):
        cv_lines(out, str(both), "fr")
    with pytest.raises(OutputPathError):
        cv_lines(out, str(tmp_path), None)  # outside the output folder
    with pytest.raises(ProfileValidationError):
        cv_lines(out, "", None)


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    monkeypatch.setenv("TAILRD_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("TAILRD_OUTPUT_DIR", str(tmp_path / "out"))
    monkeypatch.setenv("TAILRD_LLM_PROVIDER", "fake")
    get_settings.cache_clear()
    yield tmp_path
    get_settings.cache_clear()


def test_cli_due_export_and_diff(home: Path) -> None:
    out = home / "out"
    repo = TrackerRepo(home / "data" / "tailrd.db")
    one = _add(repo, "Acme", _run_with_cv(out, "Acme", ["Skills", "Java"]))
    two = _add(repo, "Beta", _run_with_cv(out, "Beta", ["Skills", "Python"]))
    assert "Nothing to follow up on" in runner.invoke(cli_app, ["tracker", "due"]).output
    done = runner.invoke(
        cli_app, ["tracker", "set", str(one.id), "applied", "--follow-up", "2020-01-01"]
    )
    assert done.exit_code == 0
    assert "follow up since 2020-01-01: Acme" in runner.invoke(cli_app, ["tracker", "due"]).output
    assert (
        runner.invoke(
            cli_app, ["tracker", "set", str(one.id), "applied", "--follow-up", "soon"]
        ).exit_code
        == 1
    )

    printed = runner.invoke(cli_app, ["tracker", "export"]).output
    assert "Acme" in printed and "follow_up_on" in printed
    target = home / "apps.csv"
    assert runner.invoke(cli_app, ["tracker", "export", "--out", str(target)]).exit_code == 0
    assert "Beta" in target.read_text(encoding="utf-8")

    shown = runner.invoke(cli_app, ["tracker", "diff", str(one.id), str(two.id)])
    assert shown.exit_code == 0 and "- Java" in shown.output and "+ Python" in shown.output
    assert runner.invoke(cli_app, ["tracker", "diff", "1", "99"]).exit_code == 1


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    settings = Settings(  # type: ignore[call-arg]
        _env_file=None,
        TAILRD_DATA_DIR=str(tmp_path / "data"),
        TAILRD_OUTPUT_DIR=str(tmp_path / "out"),
    )
    with TestClient(create_app(settings), follow_redirects=True) as c:
        c.headers["x-tailrd-token"] = c.app.state.token  # type: ignore[attr-defined]
        yield c


def test_page_reminders_csv_and_compare(client: TestClient, tmp_path: Path) -> None:
    out = tmp_path / "out"
    repo = TrackerRepo(tmp_path / "data" / "tailrd.db")
    one = _add(repo, "Acme", _run_with_cv(out, "Acme", ["Skills", "Java <b>"]))
    two = _add(repo, "Beta", _run_with_cv(out, "Beta", ["Skills", "Python"]))
    saved = client.post(f"/tracker/{one.id}", data={"status": "applied", "follow_up": "2020-01-01"})
    assert (
        "Time to follow up" in saved.text
        and 'Acme, Dev <span class="muted">(since 2020-01-01)' in saved.text
    )
    assert (
        client.post(f"/tracker/{one.id}", data={"status": "applied", "follow_up": "x"}).status_code
        == 400
    )

    export = client.get("/tracker/export.csv")
    assert (
        export.headers["content-type"].startswith("text/csv")
        and "attachment" in export.headers["content-disposition"]
    )
    assert "Acme" in export.text and "Beta" in export.text

    page = client.get("/tracker/compare", params={"a": one.id, "b": two.id}).text
    assert "Removed: </span>Java &lt;b&gt;" in page and "Added: </span>Python" in page
    same = client.get("/tracker/compare", params={"a": one.id, "b": one.id}).text
    assert "same text" in same
    assert client.get("/tracker/compare", params={"a": 1, "b": 99}).status_code == 400
    assert "Compare two CVs" in client.get("/tracker").text

    _add(repo, "Acme Berlin")  # no documents, so there is nothing to compare
    choices = client.get("/tracker/compare/choices", params={"q": "acme dev"}).json()
    assert choices == [{"id": one.id, "label": f"Acme, Dev (#{one.id})"}]
    assert len(client.get("/tracker/compare/choices").json()) == 2
    assert client.get("/tracker/compare/choices", params={"q": "zzz"}).json() == []

    served = client.get(f"/tracker/{one.id}/files/CV_Acme_J1.pdf")
    assert served.status_code == 200 and served.headers["content-type"] == "application/pdf"
    assert client.get(f"/tracker/{one.id}/files/missing.pdf").status_code == 404
    assert client.get("/tracker/999/files/CV_Acme_J1.pdf").status_code == 404


def test_applications_can_be_imported_from_the_exported_csv(
    client: TestClient, tmp_path: Path
) -> None:
    repo = TrackerRepo(tmp_path / "data" / "tailrd.db")
    one = _add(repo, "Acme")
    repo.set_status(one.id, "interview", date(2026, 11, 8), "Call =SUM(A1)")  # type: ignore[arg-type]
    _add(repo, "Beta")
    csv_text = client.get("/tracker/export.csv").text
    page = client.get("/tracker").text
    assert "Export applications" in page and "Import applications" in page

    r = client.post("/tracker/import", files={"file": ("apps.csv", csv_text.encode())})
    assert r.status_code == 200 and "Imported 0 applications. 2 already in the list" in r.text
    for a in repo.list_all():
        repo.delete(a.id)  # type: ignore[arg-type]
    r = client.post("/tracker/import", files={"file": ("apps.csv", csv_text.encode())})
    assert "Imported 2 applications." in r.text
    rows = {a.company: a for a in repo.list_all()}
    assert rows["Acme"].status == "interview" and rows["Acme"].notes == "Call =SUM(A1)"
    assert [a.company for a in repo.list_all()] == ["Beta", "Acme"]  # the same order as before


def test_import_rejects_files_that_are_not_application_lists(client: TestClient) -> None:
    r = client.post("/tracker/import", files={"file": ("x.csv", b"a,b\n1,2\n")})
    assert r.status_code == 400 and "company and role" in r.text
    r = client.post("/tracker/import", files={"file": ("x.csv", b"\xff\xfe\x00bad")})
    assert r.status_code == 400
    assert client.post("/tracker/import").status_code == 400
    ok = b"company,role,status,applied_on\nZed,Dev,nonsense,not-a-date\n,NoCompany,,\n"
    r = client.post("/tracker/import", files={"file": ("x.csv", ok)})
    assert "Imported 1 application." in r.text


def test_import_skips_applications_that_are_already_listed(
    client: TestClient, tmp_path: Path
) -> None:
    repo = TrackerRepo(tmp_path / "data" / "tailrd.db")
    _add(repo, "Acme")  # Acme, Dev, reference "Ac"
    rows = (
        "company,role,job_id,status\n"
        "Acme,Dev,,applied\n"  # same company and role, no reference: the same application
        "ACME,dev (m/w/d),AC,draft\n"  # same, whatever the case or the (m/w/d) marker
        "Acme,Dev,OTHER-9,draft\n"  # two different references: another posting
        "Acme,Ops,Ac,draft\n"  # another role
        "Zed,Dev,Z1,draft\n"
        "Zed,Dev,Z1,draft\n"  # twice in the file
    )
    r = client.post("/tracker/import", files={"file": ("apps.csv", rows.encode())})
    assert "Imported 3 applications. 3 already in the list were skipped." in r.text
    assert sorted((a.company, a.role, a.job_id) for a in repo.list_all()) == [
        ("Acme", "Dev", "Ac"), ("Acme", "Dev", "OTHER-9"), ("Acme", "Ops", "Ac"), ("Zed", "Dev", "Z1"),
    ]  # fmt: skip


def test_applied_and_interview_default_to_seven_day_reminder(tmp_path: Path) -> None:
    repo = TrackerRepo(tmp_path / "t.db")
    first = _add(repo, "Acme")
    second = _add(repo, "Beta")
    assert first.id is not None and second.id is not None

    # Moving draft -> interview plans a 7-day follow-up by default.
    iv = repo.set_status(first.id, "interview", date(2026, 11, 10))
    assert iv is not None and iv.follow_up_on == date(2026, 11, 17)

    # Moving draft -> applied -> interview resets the default 7-day reminder on the new stage.
    ap = repo.set_status(second.id, "applied", date(2026, 11, 1))
    assert ap is not None and ap.follow_up_on == date(2026, 11, 8)
    ap_iv = repo.set_status(second.id, "interview", date(2026, 11, 5))
    assert ap_iv is not None and ap_iv.follow_up_on == date(2026, 11, 12)

    # Explicit clear removes both date and timestamp instead of re-applying default.
    cleared = repo.set_status(second.id, "applied", date(2026, 11, 6), clear_follow_up=True)
    assert cleared is not None and cleared.follow_up_on is None and cleared.follow_up_at is None


def test_follow_up_datetime_picker_saves_time_and_respects_due_time(
    client: TestClient, tmp_path: Path
) -> None:
    repo = TrackerRepo(tmp_path / "data" / "tailrd.db")
    app = _add(repo, "Acme")
    assert app.id is not None

    # Tracker form uses a calendar date+time picker (<input type="datetime-local">).
    html = client.get("/tracker").text
    assert f'id="follow-{app.id}" name="follow_up" type="datetime-local"' in html

    # Saving a datetime-local value stores both date and timestamp.
    saved = client.post(
        f"/tracker/{app.id}", data={"status": "interview", "follow_up": "2026-12-20T14:30"}
    )
    assert saved.status_code == 200
    stored = repo.get(app.id)
    assert stored is not None
    assert stored.follow_up_on == date(2026, 12, 20)
    assert stored.follow_up_at is not None
    assert (stored.follow_up_at.hour, stored.follow_up_at.minute) == (14, 30)

    # Time-aware due check: not due 5 minutes before, due at the chosen minute.
    before = datetime(2026, 12, 20, 14, 25, tzinfo=stored.follow_up_at.tzinfo)
    at_time = datetime(2026, 12, 20, 14, 30, tzinfo=stored.follow_up_at.tzinfo)
    assert repo.due(date(2026, 12, 20), now=before) == []
    assert [a.id for a in repo.due(date(2026, 12, 20), now=at_time)] == [app.id]

    # Snoozing preserves the chosen hour and minute 7 days from today.
    snoozed = client.post(f"/tracker/{app.id}/follow-up", data={"action": "snooze"})
    assert snoozed.status_code == 200
    after_snooze = repo.get(app.id)
    assert after_snooze is not None and after_snooze.follow_up_at is not None
    assert (after_snooze.follow_up_at.hour, after_snooze.follow_up_at.minute) == (14, 30)

    # Clearing the field removes both date and timestamp.
    client.post(f"/tracker/{app.id}", data={"status": "interview", "follow_up": ""})
    cleared = repo.get(app.id)
    assert cleared is not None and cleared.follow_up_on is None and cleared.follow_up_at is None


def test_csv_import_understands_common_status_words() -> None:
    words = {
        "sent": "applied",
        " Beworben ": "applied",
        "Vorstellungsgespräch": "interview",
        "Zusage": "offer",
        "ABSAGE": "rejected",
        "zurückgezogen": "withdrawn",
        "Rejected": "rejected",
        "not sent": "draft",
        "": "draft",
    }
    text = "company,role,status\n" + "".join(f"Acme,Dev,{w}\n" for w in words)
    assert [a.status for a in from_csv(text)] == list(words.values())
