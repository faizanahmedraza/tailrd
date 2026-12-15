from collections.abc import Iterator
from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from tailrd.api.main import create_app
from tailrd.cli import app as cli_app
from tailrd.config import Settings, get_settings
from tailrd.models.application import Application
from tailrd.tracker.repo import TrackerRepo

runner = CliRunner()


def _add(repo: TrackerRepo, company: str, role: str, key: str) -> Application:
    return repo.add(Application(company=company, role=role, job_id=key, jd_hash=key))


def test_set_status_records_applied_date_once(tmp_path: Path) -> None:
    repo = TrackerRepo(tmp_path / "t.db")
    a = _add(repo, "Acme", "Dev", "A1")
    assert a.id is not None
    first = repo.set_status(a.id, "applied", date(2026, 11, 1))
    assert first is not None and first.applied_on == date(2026, 11, 1)
    later = repo.set_status(a.id, "interview", date(2026, 11, 9), "Call on Friday")
    assert later is not None and later.applied_on == date(2026, 11, 1)
    assert (later.status, later.notes) == ("interview", "Call on Friday")
    assert repo.set_status(999, "offer", date(2026, 11, 9)) is None
    assert [r.company for r in repo.list_all("interview")] == ["Acme"]
    assert repo.list_all("offer") == []


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    monkeypatch.setenv("TAILRD_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("TAILRD_LLM_PROVIDER", "fake")
    get_settings.cache_clear()
    yield tmp_path
    get_settings.cache_clear()


def test_cli_list_and_set(home: Path) -> None:
    assert "No applications yet" in runner.invoke(cli_app, ["tracker", "list"]).output
    repo = TrackerRepo(home / "data" / "tailrd.db")
    first = _add(repo, "Acme", "Dev", "A1")
    _add(repo, "Beta", "Ops", "B1")
    done = runner.invoke(cli_app, ["tracker", "set", str(first.id), "applied", "--note", "sent"])
    assert done.exit_code == 0 and "is now applied" in done.output
    shown = runner.invoke(cli_app, ["tracker", "list", "--status", "applied"]).output
    assert "Acme" in shown and "Beta" not in shown
    assert runner.invoke(cli_app, ["tracker", "set", "99", "applied"]).exit_code == 1
    bad = runner.invoke(cli_app, ["tracker", "set", "1", "dancing"])
    assert bad.exit_code == 1 and "Status must be one of" in bad.output
    assert runner.invoke(cli_app, ["tracker", "list", "--status", "x"]).exit_code == 1


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    settings = Settings(_env_file=None, TAILRD_DATA_DIR=str(tmp_path / "data"))  # type: ignore[call-arg]
    with TestClient(create_app(settings), follow_redirects=True) as c:
        c.headers["x-tailrd-token"] = c.app.state.token  # type: ignore[attr-defined]
        yield c


def test_page_lists_filters_and_saves(client: TestClient, tmp_path: Path) -> None:
    assert "No applications yet" in client.get("/tracker").text
    repo = TrackerRepo(tmp_path / "data" / "tailrd.db")
    a = _add(repo, "Acme <b>", "Dev", "A1")
    _add(repo, "Beta", "Ops", "B1")
    page = client.get("/tracker").text
    assert "Acme &lt;b&gt;" in page and "Beta" in page  # escaped
    saved = client.post(f"/tracker/{a.id}", data={"status": "interview", "notes": "Friday"})
    assert saved.status_code == 200 and "is now interview" in saved.text and "Friday" in saved.text
    only = client.get("/tracker", params={"status": "interview"}).text
    # The In progress card above the results has a table of its own, so look inside the results only.
    assert "data-live-refresh" in only and 'aria-label="Refresh applications"' in only
    assert "status=interview" in only.split("data-live-refresh")[0].rsplit("href=", 1)[-1]
    results = only.split('id="tracker-results"')[1]
    table = results.split("</thead>")[1].split("</table>")[0]
    assert results.count('class="app-row"') == 1 and "Acme" in table and "Beta" not in table
    assert "No applications match" in client.get("/tracker", params={"status": "offer"}).text
    assert client.post(f"/tracker/{a.id}", data={"status": "dancing"}).status_code == 400
    assert client.post("/tracker/99", data={"status": "offer"}).status_code == 400
    assert (
        client.post(
            f"/tracker/{a.id}", data={"status": "offer"}, headers={"x-tailrd-token": "x"}
        ).status_code
        == 403
    )
