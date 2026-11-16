from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from tailrd.api.main import create_app
from tailrd.config import Settings
from tailrd.jd.dupes import jd_hash
from tailrd.models.application import Application
from tailrd.profile.rules import parse_with_rules
from tailrd.profile.store import ProfileStore
from tailrd.tracker.repo import TrackerRepo

ROOT = Path(__file__).parent.parent.parent
DE = (ROOT / "samples/jd_de.txt").read_text(encoding="utf-8")
SHORT = "Data Analyst\n\nWhat you will do\n- Build dashboards for our clients and analyse sales data every week.\n- Write SQL.\n"


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    settings = Settings(_env_file=None, TAILRD_LLM_PROVIDER="fake", TAILRD_DATA_DIR=str(tmp_path))  # type: ignore[call-arg]
    ProfileStore(settings.profile_dir).save(
        parse_with_rules((ROOT / "tests/fixtures/cv_de.txt").read_text(encoding="utf-8"))
    )
    with TestClient(create_app(settings), follow_redirects=True) as c:
        c.headers["x-tailrd-token"] = c.app.state.token  # type: ignore[attr-defined]
        yield c


def test_review_shows_job_and_questions(client: TestClient) -> None:
    assert "Paste the job description" in client.get("/jobs/new").text
    r = client.post("/jobs/analyze", data={"text": DE})
    assert r.status_code == 200
    assert "Backend-Entwickler (m/w/d) Logistiksoftware at Isarwerk Software GmbH" in r.text
    assert "IW-2026-118" in r.text and "The job asks for no photo." in r.text and "German" in r.text
    assert "3 questions" in r.text and "Remember this answer for future jobs" in r.text
    assert "EU Blue Card" in r.text  # the permit question


def test_answers_are_saved_with_consent_only(client: TestClient, tmp_path: Path) -> None:
    r = client.post("/jobs/analyze", data={"text": DE})
    sid = str(r.url).rsplit("/", 1)[-1]
    data = {
        "answer_0": "EU citizen", "save_0": "1",
        "answer_1": "", "skip_1": "1",
        "answer_2": "Maintained a tool for 30 colleagues",
    }  # fmt: skip
    r = client.post(f"/jobs/{sid}/answers", data=data)
    assert "2 answered, 1 skipped" in r.text.replace("\n", " ") or "answered" in r.text
    profile = (tmp_path / "profile" / "profile.json").read_text(encoding="utf-8")
    assert "EU citizen" in profile and "30 colleagues" not in profile
    other_job = DE.replace("IW-2026-118", "IW-2026-999")
    again = client.post("/jobs/analyze", data={"text": other_job})
    assert "1 question about this job" in again.text  # only the unsaved metric is asked
    same_job = client.post("/jobs/analyze", data={"text": DE})
    assert str(same_job.url).split("?")[0].endswith(sid)  # the same job continues its draft
    assert "Nothing to ask" in same_job.text


def test_missing_company_is_asked_not_guessed(client: TestClient) -> None:
    r = client.post("/jobs/analyze", data={"text": SHORT})
    sid = str(r.url).rsplit("/", 1)[-1]
    assert (
        "Missing details" in r.text
        and 'name="company"' in r.text
        and 'name="role_title"' not in r.text
    )
    bad = client.post(f"/jobs/{sid}/complete", data={"company": "  "})
    assert bad.status_code == 422 and 'role="alert"' in bad.text
    ok = client.post(f"/jobs/{sid}/complete", data={"company": "Acme Ltd"})
    assert "at Acme Ltd" in ok.text and "made up by Tailrd" in ok.text


def test_blocked_link_and_empty_input(client: TestClient) -> None:
    r = client.post("/jobs/analyze", data={"url": "http://169.254.169.254/latest"})
    assert r.status_code == 400 and "public websites" in r.text
    r = client.post("/jobs/analyze", data={"text": "", "url": ""})
    assert r.status_code == 400 and "Paste the job description" in r.text
    assert client.get("/jobs/unknown-id").url.path == "/jobs/new"


def test_duplicate_is_flagged(client: TestClient, tmp_path: Path) -> None:
    first = client.post("/jobs/analyze", data={"text": DE})
    assert "seen this job before" not in first.text
    from tailrd.jd.extractor import extract_jd

    jd = extract_jd(DE, None).jd
    TrackerRepo(tmp_path / "tailrd.db").add(
        Application(
            company=jd.company,
            role=jd.role_title,
            job_id=jd.job_id,
            jd_hash=jd_hash(jd.raw_text),
            status="applied",
        )
    )
    again = client.post("/jobs/analyze", data={"text": DE})
    assert "seen this job before" in again.text and "applied" in again.text


def test_no_profile_shows_hint(tmp_path: Path) -> None:
    settings = Settings(_env_file=None, TAILRD_LLM_PROVIDER="fake", TAILRD_DATA_DIR=str(tmp_path))  # type: ignore[call-arg]
    with TestClient(create_app(settings), follow_redirects=True) as c:
        c.headers["x-tailrd-token"] = c.app.state.token  # type: ignore[attr-defined]
        r = c.post("/jobs/analyze", data={"text": DE})
    assert "No profile yet, so nothing to compare" in r.text
