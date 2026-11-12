from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from tailrd.api.main import create_app
from tailrd.config import Settings
from tailrd.models.application import Application
from tailrd.profile.rules import parse_with_rules
from tailrd.profile.store import ProfileStore
from tailrd.tracker.repo import TrackerRepo

ROOT = Path(__file__).parent.parent.parent
DE = (ROOT / "samples/jd_de.txt").read_text(encoding="utf-8")


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    settings = Settings(_env_file=None, TAILRD_LLM_PROVIDER="fake", TAILRD_DATA_DIR=str(tmp_path))  # type: ignore[call-arg]
    ProfileStore(settings.profile_dir).save(
        parse_with_rules((ROOT / "tests/fixtures/cv_de.txt").read_text(encoding="utf-8"))
    )
    with TestClient(create_app(settings), follow_redirects=True) as c:
        c.headers["x-tailrd-token"] = c.app.state.token  # type: ignore[attr-defined]
        c.repo = TrackerRepo(tmp_path / "tailrd.db")  # type: ignore[attr-defined]
        yield c


def add(repo: TrackerRepo, n: int, company: str, status: str = "draft", note: str = "") -> None:
    repo.add(
        Application(
            company=company, role=f"Role {n}", job_id=f"J{n}", jd_hash=f"h{n}",
            status=status, notes=note,  # type: ignore[arg-type]
        )
    )  # fmt: skip


def rows(page: str) -> int:
    return page.count('class="app-row"')


def test_search_status_filter_and_pagination(client: TestClient) -> None:
    repo = client.repo  # type: ignore[attr-defined]
    for n in range(1, 24):
        add(
            repo,
            n,
            f"Company {n}",
            "applied" if n % 5 == 0 else "draft",
            "remote" if n == 7 else "",
        )
    first = client.get("/tracker").text
    assert rows(first) == 10 and "page 1 of 3" in first and "23 applications" in first
    assert 'rel="next"' in first and 'rel="prev"' not in first
    last = client.get("/tracker", params={"page": 3}).text
    assert rows(last) == 3 and 'rel="prev"' in last and 'rel="next"' not in last
    assert rows(client.get("/tracker", params={"page": 99}).text) == 3  # clamped
    assert rows(client.get("/tracker", params={"per_page": 25}).text) == 23
    assert rows(client.get("/tracker", params={"per_page": 7}).text) == 10  # unknown size: default
    found = client.get("/tracker", params={"q": "REMOTE"}).text
    assert rows(found) == 1 and "Company 7" in found
    assert rows(client.get("/tracker", params={"q": "company remote"}).text) == 1  # all words match
    assert rows(client.get("/tracker", params={"q": "remote nothing"}).text) == 0
    applied = client.get("/tracker", params={"status": "applied"}).text
    assert rows(applied) == 4 and "Applied (4)" in applied
    both = client.get("/tracker", params={"status": "applied", "q": "company 20"}).text
    assert rows(both) == 1
    assert "No applications match" in client.get("/tracker", params={"q": "zzz"}).text


def test_rows_are_collapsed_and_the_status_filter_is_a_dropdown(client: TestClient) -> None:
    add(client.repo, 1, "Acme")  # type: ignore[attr-defined]
    page = client.get("/tracker").text
    assert 'class="app-detail" id="app-1" hidden' in page and 'aria-expanded="false"' in page
    assert '<select id="status-filter" name="status"' in page and 'class="pill-nav"' not in page
    assert 'role="search"' in page and 'name="q"' in page


def test_saving_returns_to_the_same_filtered_page(client: TestClient) -> None:
    repo = client.repo  # type: ignore[attr-defined]
    for n in range(1, 13):
        add(repo, n, f"Company {n}")
    back = "/tracker?status=&q=&per_page=10&page=2"
    r = client.post("/tracker/1", data={"status": "applied", "back": back})
    assert r.status_code == 200 and str(r.url).endswith(back)
    r = client.post("/tracker/2", data={"status": "applied", "back": "https://evil.example/"})
    assert r.url.path == "/tracker" and r.url.query == b""


def test_same_job_again_continues_the_draft(client: TestClient) -> None:
    first = client.post("/jobs/analyze", data={"text": DE})
    sid = first.url.path.rsplit("/", 1)[-1]
    again = client.post("/jobs/analyze", data={"text": DE + "\n"})  # same text, other whitespace
    assert again.url.path.endswith(sid) and "continued it" in again.text
    assert len(list((client.app.state.settings.data_dir / "drafts").glob("*.json"))) == 1  # type: ignore[attr-defined]
    link_dupe = client.post(
        "/jobs/analyze", data={"text": DE.replace("IW-2026-118", "IW-2026-999")}
    )
    assert not link_dupe.url.path.endswith(sid)
    assert client.get("/").text.count("/discard") == 2


def test_steps_link_back_to_every_level_reached(client: TestClient) -> None:
    sid = client.post("/jobs/analyze", data={"text": DE}).url.path.rsplit("/", 1)[-1]
    review = client.get(f"/jobs/{sid}").text
    assert 'aria-current="step"' in review and 'href="/jobs/new"' in review
    assert f'href="/jobs/{sid}/options"' not in review  # not reached yet
    done = client.post(f"/jobs/{sid}/answers", data={"skip_0": "1", "skip_1": "1", "skip_2": "1"})
    assert 'class="step-link"' in done.text and f'href="/jobs/{sid}/options"' in done.text
    options = client.get(f"/jobs/{sid}/options").text
    assert f'href="/jobs/{sid}"' in options and 'href="/jobs/new"' in options
    assert f'href="/jobs/{sid}/report"' not in options  # nothing generated yet
    back = client.get(f"/jobs/{sid}").text  # left at step 3: step 3 stays clickable
    assert f'href="/jobs/{sid}/options"' in back
