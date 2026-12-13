import json
from pathlib import Path

import pytest

from tailrd.config import Settings
from tailrd.errors import ProfileValidationError
from tailrd.essays.service import (
    find_tracker_matches,
    list_sheets,
    search_tracker_applications,
    target_for_application,
    target_for_job,
    write_and_save,
)
from tailrd.essays.store import SHEET_JSON, SHEET_MD, AnswerSheetStore, SavedAnswer
from tailrd.llm.fake import FakeLlmClient
from tailrd.models.application import Application
from tailrd.output.writer import DocFile, write_outputs
from tailrd.profile.rules import parse_with_rules
from tailrd.tracker.repo import TrackerRepo

ROOT = Path(__file__).parent.parent.parent
PROFILE = parse_with_rules((ROOT / "tests/fixtures/cv_en.txt").read_text(encoding="utf-8"))
FACT = "At BrightMart I built weekly sales dashboards in Power BI that 12 store managers use every week."


def _settings(tmp_path: Path) -> Settings:
    return Settings(  # type: ignore[call-arg]
        _env_file=None,
        TAILRD_LLM_PROVIDER="fake",
        TAILRD_DATA_DIR=str(tmp_path / "data"),
        TAILRD_OUTPUT_DIR=str(tmp_path / "out"),
    )


def _llm(text: str = FACT) -> FakeLlmClient:
    return FakeLlmClient(lambda _r: json.dumps({"text": text, "source_ids": ["exp-1.b1"]}))


def test_answer_sheet_store_add_edit_delete_and_markdown(tmp_path: Path) -> None:
    folder = tmp_path / "out" / "Acme-GmbH" / "Data-Analyst"
    store = AnswerSheetStore(folder)
    assert not store.exists()

    first = store.add(
        SavedAnswer(id="", question="Tell us more about yourself.", text=FACT, lang="en"),
        company="Acme GmbH",
        role="Data Analyst",
        application_id=7,
    )
    assert first.id == "q-1" and store.exists()
    assert (folder / SHEET_JSON).is_file() and (folder / SHEET_MD).is_file()
    md = (folder / SHEET_MD).read_text(encoding="utf-8")
    assert "Acme GmbH - Data Analyst" in md and "Tracker application #7" in md and FACT in md

    updated = store.update_text("q-1", FACT + " I focus on reliable metrics.")
    assert updated.edited is True and updated.updated_at is not None
    assert "reliable metrics" in (folder / SHEET_MD).read_text(encoding="utf-8")

    with pytest.raises(ProfileValidationError, match="empty"):
        store.update_text("q-1", "   ")

    assert store.delete("q-1") is True
    assert store.delete("q-1") is False
    assert store.load().answers == []


def test_find_tracker_matches_checks_every_status_and_orders_best_first() -> None:
    apps = [
        Application(
            id=1,
            company="Siemens Healthineers",
            role="Data Analyst",
            job_id="1",
            jd_hash="a",
            status="rejected",
        ),
        Application(
            id=2,
            company="Siemens AG",
            role="Product Manager",
            job_id="2",
            jd_hash="b",
            status="interview",
        ),
        Application(
            id=3,
            company="Siemens GmbH",
            role="Backend Engineer (m/w/d)",
            job_id="3",
            jd_hash="c",
            status="withdrawn",
        ),
        Application(
            id=4,
            company="Bosch GmbH",
            role="Backend Engineer",
            job_id="4",
            jd_hash="d",
            status="applied",
        ),
    ]
    matches = find_tracker_matches(apps, "Siemens", "Backend Engineer")
    assert [(m.application.id, m.kind) for m in matches] == [
        (3, "same_job"),
        (2, "same_company"),
        (1, "similar_company"),
    ]
    assert [a.id for a in search_tracker_applications(apps, "#2")] == [2]
    assert [a.id for a in search_tracker_applications(apps, "3")] == [3]
    assert [a.id for a in search_tracker_applications(apps, "bosch")] == [4]
    assert [a.id for a in search_tracker_applications(apps, "interview")] == [2]


def test_answers_tie_to_tracker_folder_not_database_and_survive_regeneration(
    tmp_path: Path,
) -> None:
    settings = _settings(tmp_path)
    repo = TrackerRepo(settings.data_dir / "tailrd.db")
    run_dir = settings.output_dir / "Acme-GmbH" / "Data-Analyst_REQ-9"
    run_dir.mkdir(parents=True)
    (run_dir / "jd.txt").write_text(
        "Acme GmbH\nData Analyst\nPower BI dashboards.", encoding="utf-8"
    )
    app = repo.add(
        Application(
            company="Acme GmbH",
            role="Data Analyst",
            job_id="REQ-9",
            jd_hash="hash-9",
            status="interview",
            run_dir=str(run_dir),
        )
    )

    target = target_for_application(settings, app)
    assert target.folder.resolve() == run_dir.resolve()
    assert "Power BI" in target.jd.raw_text

    saved = write_and_save(
        target,
        PROFILE,
        _llm(),
        "Tell us more about your analytics work.",
        None,
        profile_name="Data Profile",
    )
    assert saved.id == "q-1"
    assert (run_dir / SHEET_JSON).is_file() and (run_dir / SHEET_MD).is_file()

    # Regenerating CV/letter into the same folder must never remove the saved answer sheet.
    write_outputs(
        settings.output_dir,
        company="Acme GmbH",
        full_name="Alex Morgan",
        docs=[DocFile("cv", "en", b"%PDF-1.4")],
        analyses={"en": "# Report"},
        jd_text="Acme GmbH\nData Analyst",
        role="Data Analyst",
        job_id="REQ-9",
    )
    assert (run_dir / SHEET_JSON).is_file() and (run_dir / SHEET_MD).is_file()
    assert len(AnswerSheetStore(run_dir).load().answers) == 1

    # Standalone job writes only into output/<company>/<role>, never into tailrd.db.
    before_count = len(repo.list_all())
    standalone = target_for_job(settings, "Nordic Labs", "BI Engineer")
    write_and_save(standalone, PROFILE, _llm(), "Why Nordic Labs?", 400)
    assert len(repo.list_all()) == before_count
    assert (standalone.folder / SHEET_JSON).is_file()

    sheets = list_sheets(settings)
    assert len(sheets) == 2
    by_company = {s.company: s for s in sheets}
    assert by_company["Acme GmbH"].application is not None
    assert by_company["Acme GmbH"].application.id == app.id
    assert by_company["Nordic Labs"].application is None
