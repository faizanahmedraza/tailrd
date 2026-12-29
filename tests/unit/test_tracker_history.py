"""Status history, application details, reply numbers and answers as sent."""

import json
import sqlite3
from datetime import UTC, date, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from tailrd.api.main import create_app
from tailrd.cli import app as cli
from tailrd.config import Settings, get_settings
from tailrd.errors import ProfileValidationError
from tailrd.essays.store import AnswerSheetStore, SavedAnswer
from tailrd.models.application import Application, Status
from tailrd.tracker.export import from_csv, to_csv
from tailrd.tracker.replies import by_cv_version, by_source, past_results, source_group
from tailrd.tracker.repo import TrackerRepo


def make(repo: TrackerRepo, company: str, *statuses: Status, source: str = "", cv: str = "") -> int:
    app = repo.add(
        Application(
            company=company, role="Engineer", job_id="", jd_hash=company, source=source,
            cv_version=cv,
        )
    )  # fmt: skip
    assert app.id is not None
    for n, status in enumerate(statuses):
        repo.set_status(app.id, status, date(2020, 12, 17 + n))
    return app.id


def test_every_status_change_is_kept_with_its_date(tmp_path: Path) -> None:
    repo = TrackerRepo(tmp_path / "t.db")
    app_id = make(repo, "Isarwerk", "applied", "interview")
    received = datetime(2020, 12, 28, 9, tzinfo=UTC)
    repo.set_status(app_id, "rejected", date(2020, 12, 28), applied_at=received)
    repo.set_status(app_id, "rejected", date(2020, 12, 29), "only the note changed")
    steps = repo.histories()[app_id]
    assert [s.status for s in steps] == ["applied", "interview", "rejected"]
    assert [s.at.date() for s in steps if s.at] == [
        date(2020, 12, 17),
        date(2020, 12, 18),
        date(2020, 12, 28),
    ]
    repo.delete(app_id)
    assert app_id not in repo.histories()


def test_existing_database_gets_only_known_dates(tmp_path: Path) -> None:
    db = tmp_path / "t.db"
    conn = sqlite3.connect(db)
    conn.execute(
        "CREATE TABLE applications (id INTEGER PRIMARY KEY AUTOINCREMENT, company TEXT NOT NULL,"
        " role TEXT NOT NULL, job_id TEXT NOT NULL, jd_hash TEXT NOT NULL, status TEXT NOT NULL,"
        " applied_on TEXT, notes TEXT NOT NULL DEFAULT '', run_dir TEXT NOT NULL DEFAULT '',"
        " created_at TEXT NOT NULL)"
    )
    for name, status, applied in (
        ("A", "draft", None), ("B", "applied", "2026-11-02"), ("C", "rejected", "2026-11-03"),
    ):  # fmt: skip
        conn.execute(
            "INSERT INTO applications (company, role, job_id, jd_hash, status, applied_on,"
            " created_at) VALUES (?, 'Dev', '', '', ?, ?, '2026-11-01T00:00:00+00:00')",
            (name, status, applied),
        )
    conn.commit()
    conn.close()
    repo = TrackerRepo(db)
    for _ in range(2):  # the backfill runs once
        found = {
            k: [(s.status, s.at and s.at.date().isoformat()) for s in v]
            for k, v in repo.histories().items()
        }
        assert found == {
            2: [("applied", "2026-11-02")],
            3: [("applied", "2026-11-03"), ("rejected", None)],
        }
    assert repo.list_all()[0].job_url == ""


def test_reply_numbers_per_board_and_cv_version(tmp_path: Path) -> None:
    repo = TrackerRepo(tmp_path / "t.db")
    make(repo, "A", "applied", "interview", "rejected", source="LinkedIn", cv="one page")
    make(repo, "B", "applied", source="linkedin", cv="full length")
    # An email misread as an offer and corrected is not a reply.
    make(repo, "C", "applied", "offer", "applied", source="StepStone", cv="one page")
    make(repo, "D", "withdrawn", source="StepStone")  # never sent
    make(repo, "E", source="StepStone")  # draft
    make(repo, "F", "rejected")
    apps, histories = repo.list_all(), repo.histories()
    rows = {
        r.name.casefold(): (r.sent, r.interviews, r.rejected, r.no_answer)
        for r in by_source(apps, histories)
    }
    assert rows == {
        "linkedin": (2, 1, 0, 1),
        "stepstone": (1, 0, 0, 1),
        "not recorded": (1, 0, 1, 0),
    }
    assert {r.name: r.percent for r in by_cv_version(apps, histories)}["one page"] == "50.0%"


def test_one_place_typed_in_many_ways_is_one_row() -> None:
    groups = {
        "Company career page": (
            "Ashby", "Company careers page (Ashby)", "Corporate website", "Nopex careers page",
            "Company career site", "Company careers page (web search)", "Karriereseite",
        ),
        "LinkedIn": ("linkedin", "LinkedIn post by a founder"),
        "JOIN": ("JOIN", "Web search (JOIN)"),
        "Y Combinator": ("Work at a Startup", "Y Combinator jobs"),
        "Job list (spreadsheet)": ("Startup_Jobs.xlsx", "Startup job list (Excel)"),
        "Web search": ("Web search",),
        "Referral from Kim": ("Referral from Kim",),
        "": ("",),
    }  # fmt: skip
    for name, typed in groups.items():
        assert {source_group(t) for t in typed} == {name}


def test_details_are_kept_checked_and_exported(tmp_path: Path) -> None:
    repo = TrackerRepo(tmp_path / "t.db")
    app_id = make(repo, "A")
    repo.set_details(app_id, job_url=" https://jobs.example/1 ", source="JOIN", salary="50,000 EUR")
    repo.set_details(app_id, files_sent="cv.pdf")
    with pytest.raises(ProfileValidationError):
        repo.set_details(app_id, job_url="javascript:alert(1)")
    app = repo.get(app_id)
    assert app is not None
    details = (app.job_url, app.source, app.salary, app.files_sent)
    assert details == ("https://jobs.example/1", "JOIN", "50,000 EUR", "cv.pdf")
    back = from_csv(to_csv([app]))[0]
    assert (back.job_url, back.source, back.salary, back.files_sent) == details
    assert from_csv("company,role,job_url\nA,B,javascript:x\n")[0].job_url == ""


def test_sent_answers_stay_as_submitted(tmp_path: Path) -> None:
    store = AnswerSheetStore(tmp_path / "job")
    store.add(SavedAnswer(id="", question="Why us?", text="Draft"), company="A", role="B")
    sent = [("Why  us?", "Because of the data."), ("Notice period?", "4 weeks")]
    store.record_sent(sent, company="A", role="B")
    store.update_text("q-1", "Edited later")
    store.record_sent([("Notice period?", "1 month")], company="A", role="B")  # corrected
    found = {a.question: (a.text, a.sent_text) for a in store.load().answers}
    assert found == {
        "Why us?": ("Edited later", "Because of the data."),
        "Notice period?": ("4 weeks", "1 month"),
    }
    assert "Because of the data." in store.md_path.read_text(encoding="utf-8")
    with pytest.raises(ProfileValidationError):
        store.record_sent([("Salary?", " ")], company="A", role="B")


def test_cli_and_page_record_and_show_the_details(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TAILRD_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("TAILRD_OUTPUT_DIR", str(tmp_path / "out"))
    repo = TrackerRepo(tmp_path / "data" / "tailrd.db")
    app_id = make(repo, "Isarwerk")
    get_settings.cache_clear()
    run = CliRunner().invoke
    args = ["tracker", "set", str(app_id), "applied", "--link", "https://jobs.example/1"]
    args += ["--found-on", "LinkedIn", "--salary", "52000", "--sent-file", "out/cv.pdf"]
    assert run(cli, args).exit_code == 0
    payload = json.dumps([{"question": "Why us?", "answer": "The data."}])
    assert run(cli, ["tracker", "sent-answers", str(app_id), "-"], input=payload).exit_code == 0
    assert run(cli, ["tracker", "sent-answers", str(app_id), "-"], input="[1]").exit_code != 0
    shown = run(cli, ["tracker", "show", str(app_id)]).output
    for text in ("https://jobs.example/1", "LinkedIn", "52000", "cv.pdf", "applied"):
        assert text in shown
    assert (
        "LinkedIn: 1 sent, 0 interviews (0.0%), 0 rejected, 1 no answer"
        in run(cli, ["tracker", "replies"]).output
    )
    assert "The data." in run(cli, ["job", "answers", "--app", str(app_id)]).output

    settings = Settings(  # type: ignore[call-arg]
        _env_file=None,
        TAILRD_DATA_DIR=str(tmp_path / "data"),
        TAILRD_OUTPUT_DIR=str(tmp_path / "out"),
    )
    with TestClient(create_app(settings)) as client:
        client.headers["x-tailrd-token"] = client.app.state.token  # type: ignore[attr-defined]
        page = client.get("/tracker").text
        assert 'href="https://jobs.example/1"' in page and "Results by job board" in page
        assert "The data." in client.get(f"/answers/export.md?app={app_id}").text
        client.post(f"/tracker/{app_id}", data={"status": "applied"})  # without the boxes: kept
        kept = repo.get(app_id)
        assert kept is not None and kept.salary == "52000"
        form = {"status": "applied", "details": "1", "source": "JOIN"}
        client.post(f"/tracker/{app_id}", data=form)
        changed = repo.get(app_id)
        assert changed is not None and (changed.source, changed.salary) == ("JOIN", "")


def test_past_results_count_finished_jobs_and_prefer_similar_ones(tmp_path: Path) -> None:
    repo = TrackerRepo(tmp_path / "t.db")

    def add(role: str, *steps: tuple[Status, date]) -> None:
        n = len(repo.list_all())
        app = repo.add(Application(company=f"C{n}", role=role, job_id="", jd_hash=str(n)))
        assert app.id is not None
        for status, day in steps:
            repo.set_status(app.id, status, day)

    old, new, today = date(2020, 10, 1), date(2020, 12, 10), date(2020, 12, 17)
    add("Senior Back-End Engineer (m/w/d)", ("applied", old), ("interview", new), ("rejected", new))
    add("Backend Developer", ("applied", old))  # no answer for weeks: no interview
    add("Backend Developer", ("applied", new))  # still open
    add("Backend Developer")  # never sent
    add("Backend Developer", ("applied", old), ("withdrawn", new))
    add("Data Analyst", ("applied", new), ("rejected", new))

    def results(role: str) -> tuple[int, int, bool]:
        r = past_results(repo.list_all(), repo.histories(), role, today)
        return r.sent, r.interviews, r.similar

    assert results("Backend Engineer") == (3, 1, False)  # too few similar ones: all jobs
    for _ in range(50):
        add("Backend Developer", ("applied", old))
    assert results("Backend Engineer") == (52, 1, True)
