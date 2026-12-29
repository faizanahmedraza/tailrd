import json
from pathlib import Path

import pytest

from tailrd.config import Settings
from tailrd.errors import ProfileValidationError
from tailrd.essays.service import (
    find_tracker_matches,
    list_sheets,
    regenerate_answers,
    search_tracker_applications,
    target_for_application,
    target_for_job,
    write_and_save,
)
from tailrd.essays.store import SHEET_JSON, SHEET_MD, AnswerSheetStore, SavedAnswer
from tailrd.llm.base import LlmRequest
from tailrd.llm.fake import FakeLlmClient
from tailrd.models.application import Application
from tailrd.output.writer import DocFile, write_outputs
from tailrd.profile.rules import parse_with_rules
from tailrd.tracker.repo import TrackerRepo

ROOT = Path(__file__).parent.parent.parent
PROFILE = parse_with_rules((ROOT / "tests/fixtures/cv_en.txt").read_text(encoding="utf-8"))
FACT = "At BrightMart I built weekly sales dashboards in Power BI that 12 store managers use every week."
FACT_2 = "At BrightMart I cut report preparation time from 6 hours to 1 hour by automating SQL and Python scripts."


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


def test_answer_sheet_store_replace_many_preserves_order_and_resets_edited(
    tmp_path: Path,
) -> None:
    folder = tmp_path / "out" / "Acme-GmbH" / "Data-Analyst"
    store = AnswerSheetStore(folder)
    saved = store.add_many(
        [
            SavedAnswer(id="", question="Why Acme?", text=FACT, lang="en"),
            SavedAnswer(id="", question="Tell us more.", text=FACT, lang="en", limit=400),
        ],
        company="Acme GmbH",
        role="Data Analyst",
    )
    created_first = saved[0].created_at
    store.update_text("q-1", FACT + " Manual tweak.")
    assert store.get("q-1").edited is True

    replaced = store.replace_many(
        {
            "q-1": SavedAnswer(
                id="q-1",
                question="Why Acme?",
                text=FACT_2,
                lang="en",
                profile="Data Profile",
            )
        }
    )
    assert len(replaced) == 1 and replaced[0].id == "q-1"
    assert replaced[0].edited is False and replaced[0].created_at == created_first
    assert replaced[0].updated_at is not None

    loaded = store.load().answers
    assert [a.id for a in loaded] == ["q-1", "q-2"]
    assert loaded[0].text == FACT_2 and loaded[1].text == FACT
    md = (folder / SHEET_MD).read_text(encoding="utf-8")
    assert FACT_2 in md and "Manual tweak" not in md

    with pytest.raises(ProfileValidationError, match="does not exist"):
        store.replace_many(
            {"q-99": SavedAnswer(id="q-99", question="Missing", text=FACT_2, lang="en")}
        )


def test_regenerate_answers_single_and_all_in_place(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    target = target_for_job(settings, "Nordic Labs", "BI Engineer")

    with pytest.raises(ProfileValidationError, match="no saved answers"):
        regenerate_answers(target, PROFILE, _llm(FACT_2))

    first = write_and_save(
        target,
        PROFILE,
        _llm(FACT),
        "Why Nordic Labs?",
        400,
        notes="Mention Power BI",
        profile_name="Initial",
    )
    second = write_and_save(
        target,
        PROFILE,
        _llm(FACT),
        "Tell us about automation.",
        None,
        notes="Mention SQL",
        profile_name="Initial",
    )
    target.store.update_text(first.id, FACT + " Edited by hand.")

    def regen_handler(req: LlmRequest) -> str:
        if "multiple questions" in req.system:
            return json.dumps(
                {
                    "answers": [
                        {"index": 1, "text": FACT_2, "source_ids": ["exp-1.b2"]},
                        {"index": 2, "text": FACT_2, "source_ids": ["exp-1.b2"]},
                    ]
                }
            )
        return json.dumps({"text": FACT_2, "source_ids": ["exp-1.b2"]})

    # Regenerating a single answer updates only that entry in place using 1 call.
    single_llm = FakeLlmClient(regen_handler)
    updated_one = regenerate_answers(
        target,
        PROFILE,
        single_llm,
        answer_id=first.id,
        profile_name="Refreshed",
    )
    assert len(single_llm.requests) == 1
    assert len(updated_one) == 1 and updated_one[0].id == first.id
    assert updated_one[0].text == FACT_2 and updated_one[0].edited is False
    assert updated_one[0].notes == "Mention Power BI" and updated_one[0].limit == 400
    assert target.store.get(second.id).text == FACT

    # Regenerating with a new character limit updates it; passing None with update_limit clears it.
    limit_llm = FakeLlmClient(regen_handler)
    resized = regenerate_answers(
        target,
        PROFILE,
        limit_llm,
        answer_id=first.id,
        limit=650,
        update_limit=True,
        profile_name="Resized",
    )
    assert len(limit_llm.requests) == 1 and "650" in limit_llm.requests[0].user
    assert resized[0].limit == 650 and target.store.get(first.id).limit == 650

    cleared = regenerate_answers(
        target,
        PROFILE,
        FakeLlmClient(regen_handler),
        answer_id=first.id,
        limit=None,
        update_limit=True,
        profile_name="Open",
    )
    assert cleared[0].limit is None and target.store.get(first.id).limit is None

    # Regenerating all answers batches both in 1 single AI call while keeping IDs and order.
    batch_llm = FakeLlmClient(regen_handler)
    updated_all = regenerate_answers(
        target,
        PROFILE,
        batch_llm,
        profile_name="Refreshed All",
    )
    assert len(batch_llm.requests) == 1
    assert [a.id for a in updated_all] == [first.id, second.id]
    assert all(a.text == FACT_2 and a.profile == "Refreshed All" for a in updated_all)
    assert [a.notes for a in target.store.load().answers] == ["Mention Power BI", "Mention SQL"]
