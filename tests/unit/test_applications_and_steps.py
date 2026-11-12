import re
from collections.abc import Iterator
from datetime import date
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
    settings = Settings(  # type: ignore[call-arg]
        _env_file=None,
        TAILRD_LLM_PROVIDER="fake",
        TAILRD_DATA_DIR=str(tmp_path),
        TAILRD_OUTPUT_DIR=str(tmp_path / "out"),
    )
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


def test_home_shows_three_recent_applications_with_continue_for_drafts(client: TestClient) -> None:
    repo = client.repo  # type: ignore[attr-defined]
    for n in range(1, 6):
        add(repo, n, f"Company {n}", "draft" if n % 2 else "applied")
    page = client.get("/").text
    section = page.split('id="recent-title"')[1]
    assert (
        section.count('class="app-row"') == 3
        and "Company 5" in section
        and "Company 2" not in section
    )
    assert section.count("/resume") == 2  # drafts 5 and 3 (4 is applied)
    assert section.count("/delete") == 3 and section.count('href="/tracker/') == 3
    assert ">Actions<" in section
    assert "View all (5)" in page


def test_applications_are_numbered_in_order_and_can_be_sorted(client: TestClient) -> None:
    repo = client.repo  # type: ignore[attr-defined]
    for n, company in enumerate(["Bravo", "Alpha", "Charlie"], start=1):
        add(repo, n, company)
    repo.update(1, applied_on=date(2026, 1, 5))
    repo.update(2, applied_on=date(2026, 1, 9))

    def listing(**params: str) -> list[tuple[str, str]]:
        page = client.get("/tracker", params=params).text
        return re.findall(
            r'class="col-num">(\d+)</td>\s*<td class="cell-text"><strong>(\w+)<', page
        )

    assert listing() == [("1", "Charlie"), ("2", "Alpha"), ("3", "Bravo")]  # newest first
    assert listing(sort="added", dir="asc") == [("1", "Bravo"), ("2", "Alpha"), ("3", "Charlie")]
    assert [c for _, c in listing(sort="company")] == ["Alpha", "Bravo", "Charlie"]
    assert [n for n, _ in listing(sort="company", dir="desc")] == ["1", "2", "3"]
    assert [c for _, c in listing(sort="applied", dir="desc")] == ["Alpha", "Bravo", "Charlie"]
    assert [c for _, c in listing(sort="applied", dir="asc")] == ["Bravo", "Alpha", "Charlie"]
    assert [c for _, c in listing(sort="nonsense", dir="sideways")] == ["Charlie", "Alpha", "Bravo"]
    page = client.get("/tracker", params={"sort": "company"}).text
    assert 'aria-sort="ascending"' in page and "sort=company&amp;dir=desc" in page


def test_numbers_continue_on_the_next_page(client: TestClient) -> None:
    for n in range(1, 13):
        add(client.repo, n, f"Company{n}")  # type: ignore[attr-defined]
    page = client.get("/tracker", params={"page": 2}).text
    assert re.findall(r'class="col-num">(\d+)<', page) == ["11", "12"]


def test_view_shows_the_application_and_delete_removes_it(client: TestClient) -> None:
    repo = client.repo  # type: ignore[attr-defined]
    add(repo, 1, "Acme", "applied", "Call on Friday")
    add(repo, 2, "Birch")
    detail = client.get("/tracker/1").text
    assert "Acme" in detail and "Role 1" in detail and "Call on Friday" in detail
    assert 'data-confirm="Delete' in detail
    assert 'href="/tracker/1"' not in detail and ">View<" not in detail  # no View on its own page
    assert 'name="status"' in detail and 'name="follow_up"' in detail and 'name="notes"' in detail
    saved = client.post(
        "/tracker/1",
        data={
            "status": "interview",
            "follow_up": "2026-12-01",
            "notes": "Moved to Monday",
            "back": "/tracker/1",
        },
    )
    assert saved.url.path == "/tracker/1" and "Saved: Acme" in saved.text
    updated = repo.get(1)
    assert updated is not None and updated.status == "interview"
    assert updated.follow_up_on == date(2026, 12, 1) and updated.notes == "Moved to Monday"
    assert client.get("/tracker/99").status_code == 400
    r = client.post("/tracker/1/delete", data={"back": "/"})
    assert r.url.path == "/" and "Deleted: Acme" in r.text
    assert [a.company for a in repo.list_all()] == ["Birch"]
    assert client.post("/tracker/1/delete").status_code == 400
    r = client.post("/tracker/2/delete", data={"back": "https://evil.example/"})
    assert r.url.path == "/tracker" and repo.list_all() == []


def test_the_applications_table_names_its_action_column(client: TestClient) -> None:
    add(client.repo, 1, "Acme")  # type: ignore[attr-defined]
    page = client.get("/tracker").text
    assert 'class="col-action">Actions<' in page and "/tracker/1/delete" in page
    assert 'href="/tracker/1"' in page and "/tracker/1/resume" in page


def test_continue_reopens_the_job_of_a_draft_application(
    client: TestClient, tmp_path: Path
) -> None:
    from tailrd.jd.dupes import jd_hash
    from tailrd.jd.extractor import extract_jd

    out = client.app.state.settings.output_dir  # type: ignore[attr-defined]
    folder = out / "Isarwerk" / "IW_20261107-140509"
    folder.mkdir(parents=True)
    (folder / "jd.txt").write_text(DE, encoding="utf-8")
    jd = extract_jd(DE, None).jd
    app = client.repo.add(  # type: ignore[attr-defined]
        Application(
            company=jd.company, role=jd.role_title, job_id=jd.job_id,
            jd_hash=jd_hash(jd.raw_text), run_dir=str(folder),
        )
    )  # fmt: skip
    tracker = client.get("/tracker").text
    assert f'action="/tracker/{app.id}/resume"' in tracker and "Continue" in tracker
    r = client.post(f"/tracker/{app.id}/resume")
    assert r.status_code == 200 and "Options for" in r.text and jd.company in r.text
    again = client.post(f"/tracker/{app.id}/resume")  # the draft is reused, not duplicated
    assert str(again.url) == str(r.url)
    assert len(list((client.app.state.settings.data_dir / "drafts").glob("*.json"))) == 1  # type: ignore[attr-defined]


def test_continue_explains_when_the_saved_job_text_is_gone(client: TestClient) -> None:
    add(client.repo, 1, "Acme")  # type: ignore[attr-defined]
    r = client.post("/tracker/1/resume")
    assert r.status_code == 400 and "cannot be reopened" in r.text
    assert client.post("/tracker/99/resume").status_code == 400


def test_open_drafts_are_listed_on_the_applications_page(client: TestClient) -> None:
    client.post("/jobs/analyze", data={"text": DE})
    page = client.get("/tracker").text
    assert 'id="drafts-title"' in page and "Resume" in page
