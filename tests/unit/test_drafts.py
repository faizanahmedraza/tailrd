from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from tailrd.api.main import create_app
from tailrd.config import Settings
from tailrd.jd.drafts import DraftRecord, DraftStore
from tailrd.jd.dupes import jd_hash
from tailrd.jd.extractor import extract_jd
from tailrd.models.application import Application
from tailrd.profile.rules import parse_with_rules
from tailrd.profile.store import ProfileStore
from tailrd.tracker.repo import TrackerRepo

ROOT = Path(__file__).parent.parent.parent
DE = (ROOT / "samples/jd_de.txt").read_text(encoding="utf-8")
SHORT = "Data Analyst\n\nWhat you will do\n- Build dashboards for our clients and analyse sales data every week.\n- Write SQL.\n"


def record(draft_id: str = "abc12345") -> DraftRecord:
    result = extract_jd(DE, None)
    return DraftRecord(id=draft_id, source=result.source, result_jd=result.jd, jd=result.jd)


def test_store_round_trip_and_listing(tmp_path: Path) -> None:
    store = DraftStore(tmp_path / "drafts")
    assert store.list_open() == []
    store.save(record("abc12345"))
    done = record("def67890")
    done.generated = True
    store.save(done)
    loaded = store.load("abc12345")
    assert (
        loaded is not None
        and loaded.jd is not None
        and loaded.jd.company == "Isarwerk Software GmbH"
    )
    assert [r.id for r in store.list_open()] == ["abc12345"]  # generated jobs are not drafts
    store.delete("abc12345")
    assert store.load("abc12345") is None


def test_another_role_with_the_same_reference_is_not_the_same_draft(tmp_path: Path) -> None:
    store = DraftStore(tmp_path / "drafts")
    store.save(record("abc12345"))
    first = record().jd
    other_text = first.model_copy(update={"raw_text": "A different posting text."})
    assert store.find_same(other_text) is not None  # same company, reference and role
    other_role = other_text.model_copy(update={"role_title": "Platform Engineer"})
    assert store.find_same(other_role) is None


def test_store_rejects_unsafe_ids_and_ignores_corrupt_files(tmp_path: Path) -> None:
    store = DraftStore(tmp_path)
    for bad in ("../evil", "a/b", "", "x"):
        assert store.load(bad) is None
        store.delete(bad)
    (tmp_path / "broken1.json").write_text("{not json", encoding="utf-8")
    assert store.load("broken1") is None and store.list_open() == []


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    s = Settings(_env_file=None, TAILRD_LLM_PROVIDER="fake", TAILRD_DATA_DIR=str(tmp_path))  # type: ignore[call-arg]
    ProfileStore(s.profile_dir).save(
        parse_with_rules((ROOT / "tests/fixtures/cv_de.txt").read_text(encoding="utf-8"))
    )
    return s


def open_client(settings: Settings) -> TestClient:
    app = create_app(settings)
    c = TestClient(app, follow_redirects=True)
    c.headers["x-tailrd-token"] = app.state.token
    return c


def test_job_survives_a_restart_and_shows_as_draft(settings: Settings) -> None:
    with open_client(settings) as first:
        r = first.post("/jobs/analyze", data={"text": DE})
        sid = str(r.url).rsplit("/", 1)[-1]
    with open_client(settings) as second:  # a new app has no jobs in memory
        home = second.get("/").text
        assert "In progress" in home and "Logistiksoftware" in home and f"/jobs/{sid}" in home
        page = second.get(f"/jobs/{sid}")
        assert "at Isarwerk Software GmbH" in page.text and "3 questions" in page.text
        assert "In progress" in second.get("/jobs/new").text


def test_answered_questions_are_not_asked_again_and_resume_goes_to_options(
    settings: Settings,
) -> None:
    with open_client(settings) as first:
        sid = str(first.post("/jobs/analyze", data={"text": DE}).url).rsplit("/", 1)[-1]
        data = {"answer_0": "EU citizen", "answer_1": "", "skip_1": "1", "answer_2": "Tool for 30"}
        first.post(f"/jobs/{sid}/answers", data=data)
    with open_client(settings) as second:
        assert "Nothing to ask" in second.get(f"/jobs/{sid}").text
        assert f'href="/jobs/{sid}/options"' in second.get("/").text


def test_incomplete_job_is_kept_and_completed_later(settings: Settings) -> None:
    with open_client(settings) as first:
        sid = str(first.post("/jobs/analyze", data={"text": SHORT}).url).rsplit("/", 1)[-1]
    with open_client(settings) as second:
        assert "Company or title missing" in second.get("/").text
        done = second.post(f"/jobs/{sid}/complete", data={"company": "Acme Ltd"})
        assert "at Acme Ltd" in done.text
    with open_client(settings) as third:
        assert "at Acme Ltd" in third.get(f"/jobs/{sid}").text


def test_discard_removes_the_draft(settings: Settings) -> None:
    with open_client(settings) as c:
        sid = str(c.post("/jobs/analyze", data={"text": DE}).url).rsplit("/", 1)[-1]
        assert DraftStore(settings.data_dir / "drafts").load(sid) is not None
        c.post(f"/jobs/{sid}/discard")
        assert DraftStore(settings.data_dir / "drafts").load(sid) is None
        assert c.get(f"/jobs/{sid}").url.path == "/jobs/new"
        assert "In progress" not in c.get("/").text


def test_tracked_jobs_are_excluded_from_open_drafts_on_home_and_tracker(settings: Settings) -> None:
    with open_client(settings) as c:
        r = c.post("/jobs/analyze", data={"text": DE})
        sid = str(r.url).rsplit("/", 1)[-1]
        assert "1 unfinished" in c.get("/").text
        assert "1 unfinished" in c.get("/tracker").text
        assert c.get("/").headers.get("cache-control") == "no-store"
        assert c.get("/tracker").headers.get("cache-control") == "no-store"

        # Once the same job is in the tracker with status 'draft', In progress shows '1 ready to apply'
        # and never double-counts the old unfinished file draft.
        jd = extract_jd(DE, None).jd
        repo = TrackerRepo(settings.data_dir / "tailrd.db")
        app = repo.add(
            Application(
                company=jd.company,
                role=jd.role_title,
                job_id=jd.job_id,
                jd_hash=jd_hash(jd.raw_text),
                status="draft",
            )
        )
        assert app.id is not None
        assert DraftStore(settings.data_dir / "drafts").load(sid) is not None
        home_html = c.get("/").text
        assert "1 ready to apply" in home_html and "1 unfinished" not in home_html
        assert f'href="/tracker?q=%23{app.id}"' in home_html
        tracker_html = c.get("/tracker").text
        assert "1 ready to apply" in tracker_html and "1 unfinished" not in tracker_html

        # Once marked applied, In progress disappears on both Home and Applications tracker.
        c.post(f"/tracker/{app.id}", data={"status": "applied", "notes": "", "follow_up": ""})
        assert "In progress" not in c.get("/").text
        assert "In progress" not in c.get("/tracker").text
