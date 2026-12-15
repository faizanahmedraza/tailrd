import re
from collections.abc import Iterator
from datetime import date, timedelta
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


def test_search_takes_several_entries_and_field_prefixes(client: TestClient) -> None:
    repo = client.repo  # type: ignore[attr-defined]
    add(repo, 1, "Siemens", "applied", "referral from Anna")
    add(repo, 2, "Bosch", "draft", "remote")
    add(repo, 3, "Zeiss", "draft", "Siemens alumni")
    add(repo, 4, "Infineon", "applied")

    def found(q: str) -> set[str]:
        page = client.get("/tracker", params={"q": q, "per_page": 50}).text
        return {
            c for c in ("Siemens", "Bosch", "Zeiss", "Infineon") if f"<strong>{c}</strong>" in page
        }

    # Commas (or ; and |) separate entries; any entry may match.
    assert found("Bosch, Infineon") == {"Bosch", "Infineon"}
    assert found("bosch; infineon | zeiss") == {"Bosch", "Infineon", "Zeiss"}
    # Words inside one entry must all match.
    assert found("bosch remote, infineon") == {"Bosch", "Infineon"}
    assert found("bosch referral") == set()
    # A plain word that names a company does not also pull in notes that mention it
    # ("iceye, bmw" must not list an application whose note says "BMW pipeline").
    assert found("siemens") == {"Siemens"}
    assert found("siemens, bosch") == {"Siemens", "Bosch"}
    assert found("company:siemens") == {"Siemens"}
    assert found("note: siemens") == {"Zeiss"}
    assert found("ref:J2, role:4") == {"Bosch", "Infineon"}
    assert found("status:applied") == {"Siemens", "Infineon"}
    # Notes count only when an entry names no company, role or reference.
    assert found("anna") == {"Siemens"}
    assert found("remote, infineon") == {"Bosch", "Infineon"}
    # Empty entries are ignored, and the page carries the live-search hooks.
    page = client.get("/tracker", params={"q": " , ,"}).text
    assert rows(page) == 4
    assert 'data-live-search="tracker-results"' in page and 'id="tracker-results"' in page


def test_search_by_hash_number_matches_the_id_exactly(client: TestClient) -> None:
    repo = client.repo  # type: ignore[attr-defined]
    for n in range(1, 13):
        add(repo, n, f"Firm {n}", note="see #3" if n == 5 else "")

    def ids(q: str) -> set[int]:
        page = client.get("/tracker", params={"q": q, "per_page": 50}).text
        return {int(m) for m in re.findall(r'<td class="col-num">(\d+)</td>', page)}

    assert ids("#1") == {1}  # not 10, 11, 12 or "Firm 1"
    assert ids("#3") == {3}  # not the note that mentions "#3"
    assert ids("#2, #11") == {2, 11}
    assert ids("#10-12") == {10, 11, 12}
    assert ids("#12-10") == {10, 11, 12}
    assert ids("#4 firm") == {4}
    assert ids("#4 bosch") == set()
    assert ids("#99") == set()
    # A bare "#" is a number not typed yet: it filters nothing.
    assert len(ids("#")) == 12
    assert ids("# firm 4") == {4}
    assert ids("#, #2") == {2}


def test_updated_column_sorts_by_last_change(client: TestClient) -> None:
    repo = client.repo  # type: ignore[attr-defined]
    for n, name in enumerate(("Alpha", "Beta", "Gamma"), start=1):
        add(repo, n, name)
    repo.update(1, notes="touched last")  # Alpha changes after the others were created
    page = client.get("/tracker", params={"sort": "updated"}).text
    assert 'aria-sort="descending"' in page and "Updated" in page
    order = [page.index(f"<strong>{c}</strong>") for c in ("Alpha", "Gamma", "Beta")]
    assert order == sorted(order)  # newest change first
    assert '<td class="col-date" data-label="Updated"><time datetime=' in page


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


def test_home_shows_the_five_latest_sent_applications_without_actions(client: TestClient) -> None:
    repo = client.repo  # type: ignore[attr-defined]
    for n in range(1, 13):
        add(repo, n, f"Company {n}.", "draft" if n % 2 else "applied")
    page = client.get("/").text
    section = page.split('id="recent-title"')[1]
    assert section.count('class="app-row"') == 5
    assert "Company 12." in section and "Company 2." not in section
    assert "Company 11." not in section  # drafts have a list of their own
    drafts = page.split('id="drafts-title"')[1].split("</details>")[0]
    assert "Company 11." in drafts and drafts.count("/resume") == 4 and "All in progress" in drafts
    assert "/resume" not in section and "/delete" not in section and ">Actions<" not in section
    assert "View all (12)" in page


def test_the_number_column_shows_each_applications_id_and_can_be_sorted(client: TestClient) -> None:
    repo = client.repo  # type: ignore[attr-defined]
    for n, company in enumerate(["Bravo", "Alpha", "Charlie"], start=1):
        add(repo, n, company)
    repo.update(1, applied_on=date(2026, 1, 5))
    repo.update(2, applied_on=date(2026, 1, 9))

    def listing(**params: str) -> list[tuple[str, str]]:
        page = client.get("/tracker", params=params).text
        return re.findall(
            r'class="col-num">(\d+)</td>\s*<td class="cell-text"[^>]*><strong>(\w+)<', page
        )

    # "#" is the application's own number (as in `tailrd tracker set 3 ...`), newest first.
    assert listing() == [("3", "Charlie"), ("2", "Alpha"), ("1", "Bravo")]
    assert listing(sort="added", dir="asc") == [("1", "Bravo"), ("2", "Alpha"), ("3", "Charlie")]
    assert [c for _, c in listing(sort="company")] == ["Alpha", "Bravo", "Charlie"]
    assert listing(sort="company", dir="desc") == [("3", "Charlie"), ("1", "Bravo"), ("2", "Alpha")]
    # A filter keeps the real numbers instead of counting from 1 again.
    assert client.get("/tracker", params={"q": "alpha"}).text.count('class="col-num">2<') == 1
    assert [c for _, c in listing(sort="applied", dir="desc")] == ["Alpha", "Bravo", "Charlie"]
    assert [c for _, c in listing(sort="applied", dir="asc")] == ["Bravo", "Alpha", "Charlie"]
    assert [c for _, c in listing(sort="nonsense", dir="sideways")] == ["Charlie", "Alpha", "Bravo"]
    page = client.get("/tracker", params={"sort": "company"}).text
    assert 'aria-sort="ascending"' in page and "sort=company&amp;dir=desc" in page


def test_numbers_continue_on_the_next_page(client: TestClient) -> None:
    for n in range(1, 13):
        add(client.repo, n, f"Company{n}")  # type: ignore[attr-defined]
    page = client.get("/tracker", params={"page": 2}).text
    assert re.findall(r'class="col-num">(\d+)<', page) == [
        "2",
        "1",
    ]  # newest first: 12..3, then 2, 1


def test_delete_removes_the_application_and_there_is_no_detail_page(client: TestClient) -> None:
    repo = client.repo  # type: ignore[attr-defined]
    add(repo, 1, "Acme", "applied", "Call on Friday")
    add(repo, 2, "Birch")
    assert client.get("/tracker/1").status_code in (404, 405)
    saved = client.post(
        "/tracker/1",
        data={
            "status": "interview",
            "follow_up": "2026-12-01",
            "notes": "Moved to Monday",
            "back": "/tracker?page=1",
        },
    )
    assert saved.url.path == "/tracker" and "Saved: Acme" in saved.text
    updated = repo.get(1)
    assert updated is not None and updated.status == "interview"
    assert updated.follow_up_on == date(2026, 12, 1) and updated.notes == "Moved to Monday"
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
    assert 'href="/tracker/1"' not in page and ">View<" not in page
    assert "/tracker/1/resume" in page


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
    assert '<details class="fold fold-wide drafts-details" id="drafts" data-fold>' in page  # closed
    home = client.get("/").text
    assert '<details class="fold" id="home-drafts" data-fold open>' in home and "Resume" in home


def test_follow_up_reminders_can_be_done_snoozed_or_cleared(client: TestClient) -> None:
    repo = client.repo  # type: ignore[attr-defined]
    for n, company in enumerate(("Siemens", "Bosch", "Zeiss"), start=1):
        add(repo, n, company)
        repo.set_status(n, "applied", date(2026, 1, 1))  # reminder 2026-01-08, long due
    page = client.get("/tracker").text
    assert "Time to follow up" in page and "(3 applications)" in page
    assert 'action="/tracker/1/follow-up"' in page and 'value="snooze"' in page

    back = "/tracker?status=&q=&per_page=10&sort=added&dir=desc&page=1&fu=1"
    done = client.post("/tracker/1/follow-up", data={"action": "done", "back": back})
    assert "Its reminder is removed" in done.text and "(2 applications)" in done.text
    assert 'id="follow-up" class="fold fold-wide" data-fold open' in done.text  # panel stays open
    assert repo.get(1).follow_up_on is None and repo.get(1).status == "applied"

    client.post("/tracker/2/follow-up", data={"action": "snooze"})
    assert repo.get(2).follow_up_on == date.today() + timedelta(days=7)
    assert "(1 application)" in client.get("/tracker").text

    # Emptying "Remind me on" and saving removes the reminder too.
    client.post("/tracker/3", data={"status": "applied", "notes": "", "follow_up": ""})
    assert repo.get(3).follow_up_on is None
    assert "Time to follow up" not in client.get("/tracker").text
    assert client.post("/tracker/3/follow-up", data={"action": "nope"}).status_code == 400
    assert repo.get(3).follow_up_on is None


def test_a_reminder_done_on_home_returns_to_home(client: TestClient) -> None:
    repo = client.repo  # type: ignore[attr-defined]
    add(repo, 1, "Siemens")
    repo.set_status(1, "applied", date(2026, 1, 1))
    assert 'action="/tracker/1/follow-up"' in client.get("/").text
    done = client.post("/tracker/1/follow-up", data={"action": "done", "back": "/"})
    assert done.url.path == "/" and "Its reminder is removed" in done.text
    assert "Time to follow up" not in done.text


def test_follow_up_bulk_actions_and_filter_links(client: TestClient) -> None:
    repo = client.repo  # type: ignore[attr-defined]
    for n, company in enumerate(("Siemens", "Bosch", "Zeiss", "SAP", "Otto"), start=1):
        add(repo, n, company)
        repo.set_status(n, "applied", date(2026, 1, 1))
    repo.set_follow_up(4, date.today() + timedelta(days=30))  # not due: must stay untouched
    page = client.get("/tracker").text
    assert "Snooze all 7 days" in page and "Done all" in page
    assert "q=%231-3%2C+%235" in page or "q=%231-3%2C%20%235" in page  # "#1-3, #5"
    assert 'href="/tracker?q=%232&amp;per_page=10&amp;fu=1"' in page

    only = client.get("/tracker", params={"q": "#1-3, #5"}).text
    assert rows(only) == 4 and "<strong>SAP</strong>" not in only

    client.post("/tracker/follow-up/all", data={"action": "snooze", "ids": [1, 2, 4]})
    tomorrow_week = date.today() + timedelta(days=7)
    assert repo.get(1).follow_up_on == tomorrow_week == repo.get(2).follow_up_on
    assert repo.get(4).follow_up_on == date.today() + timedelta(days=30)  # was not due
    assert repo.get(3).follow_up_on is not None and repo.get(3).follow_up_on < date.today()

    done = client.post("/tracker/follow-up/all", data={"action": "done", "ids": [3, 5]})
    assert "Followed up on 2 applications" in done.text
    assert repo.get(3).follow_up_on is None and repo.get(5).follow_up_on is None
    assert "Time to follow up" not in client.get("/tracker").text
    assert client.post("/tracker/follow-up/all", data={"action": "nope"}).status_code == 400


def test_first_move_to_applied_with_an_empty_reminder_still_plans_one(client: TestClient) -> None:
    repo = client.repo  # type: ignore[attr-defined]
    add(repo, 1, "Siemens")
    client.post("/tracker/1", data={"status": "applied", "notes": "", "follow_up": ""})
    assert repo.get(1).follow_up_on == date.today() + timedelta(days=7)
