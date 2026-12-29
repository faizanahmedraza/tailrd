import json
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from tailrd.api.main import create_app
from tailrd.config import Settings
from tailrd.errors import ProfileValidationError
from tailrd.essays.store import SHEET_JSON, SHEET_MD, AnswerSheetStore
from tailrd.llm.base import LlmRequest
from tailrd.llm.fake import FakeLlmClient
from tailrd.mcp_server import service as mcp_service
from tailrd.mcp_server.service import McpContext
from tailrd.models.application import Application
from tailrd.profile.answers import AnswersLog
from tailrd.profile.rules import parse_with_rules
from tailrd.profile.store import ProfileStore
from tailrd.tracker.repo import TrackerRepo

ROOT = Path(__file__).parent.parent.parent
PROFILE = parse_with_rules((ROOT / "tests/fixtures/cv_en.txt").read_text(encoding="utf-8"))
FACT = "At BrightMart I built weekly sales dashboards in Power BI that 12 store managers use every week."
FACT_2 = "At BrightMart I cut report preparation time from 6 hours to 1 hour by automating SQL and Python scripts."


def _answer_llm(text: str = FACT, source_id: str = "exp-1.b1") -> FakeLlmClient:
    def handler(req: LlmRequest) -> str:
        if "multiple questions" in req.system:
            return json.dumps(
                {
                    "answers": [
                        {"index": 1, "text": text, "source_ids": [source_id]},
                        {"index": 2, "text": text, "source_ids": [source_id]},
                    ]
                }
            )
        return json.dumps({"text": text, "source_ids": [source_id]})

    return FakeLlmClient(handler)


@pytest.fixture
def env(tmp_path: Path) -> Iterator[tuple[TestClient, Settings, TrackerRepo]]:
    settings = Settings(  # type: ignore[call-arg]
        _env_file=None,
        TAILRD_LLM_PROVIDER="fake",
        TAILRD_DATA_DIR=str(tmp_path / "data"),
        TAILRD_OUTPUT_DIR=str(tmp_path / "out"),
    )
    store = ProfileStore(settings.profile_dir)
    store.save(PROFILE)
    AnswersLog(store.answers_path).record(
        "domain:retail", "Retail analytics?", "Built store-level KPI reports.", save_to_profile=True
    )
    repo = TrackerRepo(settings.data_dir / "tailrd.db")
    run_dir = settings.output_dir / "Acme-GmbH" / "Data-Analyst_REQ-1"
    run_dir.mkdir(parents=True)
    (run_dir / "jd.txt").write_text("Acme GmbH\nData Analyst\nPower BI", encoding="utf-8")
    repo.add(
        Application(
            company="Acme GmbH",
            role="Data Analyst",
            job_id="REQ-1",
            jd_hash="h1",
            status="rejected",
            run_dir=str(run_dir),
        )
    )
    with TestClient(create_app(settings, llm=_answer_llm()), follow_redirects=True) as client:
        client.headers["x-tailrd-token"] = client.app.state.token  # type: ignore[attr-defined]
        yield client, settings, repo


def test_answers_page_suggests_tracker_match_in_any_status_and_ties_to_folder(
    env: tuple[TestClient, Settings, TrackerRepo],
) -> None:
    client, _settings, repo = env
    app = repo.list_all()[0]
    assert app.id is not None

    # Live lookup returns matching tracker entry regardless of status ("rejected")
    res = client.get("/answers/lookup.json", params={"company": "Acme", "role": "Data Analyst"})
    assert res.status_code == 200
    matches = res.json()["matches"]
    assert len(matches) == 1 and matches[0]["id"] == app.id and matches[0]["status"] == "rejected"

    # Submitting company/role without link first prompts the user to tie to the tracked app
    r = client.post(
        "/answers/write",
        data={
            "company": "Acme",
            "role": "Data Analyst",
            "question": "Tell us more about yourself.",
            "limit": "",
            "notes": "Highlight dashboard impact",
        },
    )
    assert r.status_code == 200
    assert "Found in your tracker" in r.text
    assert f"app:{app.id}" in r.text
    assert "Rejected" in r.text
    assert "Highlight dashboard impact" in r.text

    # Confirming the tie writes answers.json & answers.md inside the tracked application's folder
    r = client.post(
        "/answers/write",
        data={
            "company": "Acme",
            "role": "Data Analyst",
            "question": "Tell us more about yourself.",
            "limit": "",
            "notes": "Highlight dashboard impact",
            "link": f"app:{app.id}",
        },
    )
    assert r.status_code == 200
    assert FACT in r.text
    assert f"Tracker #{app.id}" in r.text

    folder = Path(app.run_dir)
    assert (folder / SHEET_JSON).is_file() and (folder / SHEET_MD).is_file()
    sheet = AnswerSheetStore(folder).load()
    assert len(sheet.answers) == 1 and sheet.application_id == app.id
    # Database still has only the original row; answers are never stored in tailrd.db.
    assert len(repo.list_all()) == 1

    # Review & edit updates both JSON and Markdown in the folder
    edited = FACT + " I also document every data model cleanly."
    r = client.post(
        "/answers/edit",
        data={"answer_id": "q-1", "app": str(app.id), "text": edited},
    )
    assert r.status_code == 200 and "Edited" in r.text and edited in r.text
    assert edited in (folder / SHEET_MD).read_text(encoding="utf-8")

    # Export markdown endpoint works
    md = client.get(f"/answers/export.md?app={app.id}")
    assert md.status_code == 200 and edited in md.text

    # Delete removes from the folder
    r = client.post("/answers/delete", data={"answer_id": "q-1", "app": str(app.id)})
    assert r.status_code == 200 and AnswerSheetStore(folder).load().answers == []


def test_standalone_job_saves_in_folder_without_creating_tracker_row(
    env: tuple[TestClient, Settings, TrackerRepo],
) -> None:
    client, settings, repo = env
    before = len(repo.list_all())
    r = client.post(
        "/answers/write",
        data={
            "company": "Northstar AG",
            "role": "BI Specialist",
            "question": "Why Northstar?",
            "limit": "400",
        },
    )
    assert r.status_code == 200 and FACT in r.text
    assert len(repo.list_all()) == before  # not added to database
    folder = settings.output_dir / "Northstar-AG" / "BI-Specialist"
    assert (folder / SHEET_JSON).is_file() and (folder / SHEET_MD).is_file()
    # Appears in the Saved by job sidebar
    assert "Northstar AG" in client.get("/answers").text


def test_mcp_open_ended_answer_flow_and_privacy(
    env: tuple[TestClient, Settings, TrackerRepo],
) -> None:
    _client, settings, repo = env
    app = repo.list_all()[0]
    assert app.id is not None
    ctx = McpContext(settings=settings, llm=lambda _s: _answer_llm())

    # Typing a tracked company without application_id suggests the tracker match
    prompt = mcp_service.write_application_answer(
        ctx,
        "Tell us more about yourself.",
        company="Acme",
        role="Data Analyst",
    )
    assert prompt.status == "needs_tracker_choice"
    assert len(prompt.tracker_matches) == 1
    assert prompt.tracker_matches[0].application.id == app.id
    assert prompt.tracker_matches[0].application.status == "rejected"

    # Passing application_id writes into that tracked app's folder and guards PII
    written = mcp_service.write_application_answer(
        ctx,
        "Tell us more about yourself.",
        application_id=app.id,
        notes="Focus on Power BI dashboards",
    )
    assert written.status == "written" and written.answer is not None
    assert written.application_id == app.id and written.answer.text == FACT
    assert "Alex Morgan" not in written.model_dump_json()

    # Listing & editing via MCP works on the folder
    listed = mcp_service.list_application_answers(ctx, application_id=app.id)
    assert len(listed.answers) == 1 and listed.answers[0].id == "q-1"

    updated = mcp_service.update_application_answer(
        ctx, "q-1", FACT + " Ready to start soon.", application_id=app.id
    )
    assert updated.edited is True and "Ready to start soon." in updated.text
    assert "Ready to start soon." in (Path(app.run_dir) / SHEET_MD).read_text(encoding="utf-8")


def test_tracker_hash_number_jump_and_multi_question_single_api_call(
    env: tuple[TestClient, Settings, TrackerRepo],
) -> None:
    client, _settings, repo = env
    app = repo.list_all()[0]
    assert app.id is not None

    # Searching by #number via lookup.json and /answers/open
    lookup = client.get("/answers/lookup.json", params={"q": f"#{app.id}"})
    assert lookup.status_code == 200 and lookup.json()["matches"][0]["id"] == app.id

    jumped = client.get("/answers/open", params={"q": f"#{app.id}"})
    assert jumped.status_code == 200 and f"Tracker #{app.id}" in jumped.text

    # Submitting 2 questions together uses ONE single AI call and saves both in the folder
    llm = _answer_llm()
    client.app.state.llm = llm  # type: ignore[attr-defined]
    r = client.post(
        "/answers/write",
        data={
            "app": str(app.id),
            "question": ["Tell us more about yourself.", "Why this role?"],
            "limit": ["", "300"],
            "notes": ["Power BI dashboards", ""],
        },
    )
    assert r.status_code == 200
    assert len(llm.requests) == 1
    saved = AnswerSheetStore(Path(app.run_dir)).load().answers
    assert len(saved) == 2 and saved[0].limit is None and saved[1].limit == 300


def test_regenerate_single_and_all_saved_answers_via_web(
    env: tuple[TestClient, Settings, TrackerRepo],
) -> None:
    client, _settings, repo = env
    app = repo.list_all()[0]
    assert app.id is not None

    # Save two answers first
    r = client.post(
        "/answers/write",
        data={
            "app": str(app.id),
            "question": ["Tell us more about yourself.", "Why this role?"],
            "limit": ["", "300"],
            "notes": ["Power BI dashboards", "Automation"],
        },
    )
    assert r.status_code == 200
    assert "Regenerate all (2)" in r.text
    assert r.text.count('action="/answers/regenerate"') == 3  # 1 regenerate-all + 2 per-answer
    assert "Mark as sent" in r.text and 'action="/answers/sent"' in r.text
    assert 'id="ans-limit-q-1"' in r.text and 'id="ans-limit-q-2"' in r.text

    # Manually edit q-1 so we can verify regeneration clears the edited flag
    client.post(
        "/answers/edit",
        data={"answer_id": "q-1", "app": str(app.id), "text": FACT + " Hand-edited."},
    )
    folder = Path(app.run_dir)
    assert AnswerSheetStore(folder).get("q-1").edited is True

    # Regenerate a single answer (q-1) with a new character limit
    single_llm = _answer_llm(FACT_2, "exp-1.b2")
    client.app.state.llm = single_llm  # type: ignore[attr-defined]
    r = client.post(
        "/answers/regenerate",
        data={"answer_id": "q-1", "app": str(app.id), "limit": "600"},
    )
    assert r.status_code == 200
    assert "Answer regenerated and saved." in r.text
    assert len(single_llm.requests) == 1 and "600" in single_llm.requests[0].user
    after_one = AnswerSheetStore(folder).load().answers
    assert [a.id for a in after_one] == ["q-1", "q-2"]
    assert after_one[0].text == FACT_2 and after_one[0].edited is False
    assert after_one[0].limit == 600 and "/ 600 characters" in r.text
    assert after_one[1].text == FACT and after_one[1].limit == 300  # untouched

    # Clearing the character limit on regenerate switches the answer back to open-ended
    clear_llm = _answer_llm(FACT_2, "exp-1.b2")
    client.app.state.llm = clear_llm  # type: ignore[attr-defined]
    r = client.post(
        "/answers/regenerate",
        data={"answer_id": "q-2", "app": str(app.id), "limit": "", "limit_set": "1"},
    )
    assert r.status_code == 200
    assert AnswerSheetStore(folder).get("q-2").limit is None

    # Invalid character limit on regenerate is rejected cleanly
    bad = client.post(
        "/answers/regenerate",
        data={"answer_id": "q-1", "app": str(app.id), "limit": "10"},
    )
    assert bad.status_code == 400 and "between 50 and 10000" in bad.text
    assert AnswerSheetStore(folder).get("q-1").limit == 600

    # Regenerate all answers in one batched AI call
    all_llm = _answer_llm(FACT_2, "exp-1.b2")
    client.app.state.llm = all_llm  # type: ignore[attr-defined]
    r = client.post("/answers/regenerate", data={"app": str(app.id)})
    assert r.status_code == 200
    assert "Regenerated 2 answers and saved." in r.text
    assert len(all_llm.requests) == 1
    after_all = AnswerSheetStore(folder).load().answers
    assert [a.id for a in after_all] == ["q-1", "q-2"]
    assert all(a.text == FACT_2 for a in after_all)
    assert [a.notes for a in after_all] == ["Power BI dashboards", "Automation"]
    assert FACT_2 in (folder / SHEET_MD).read_text(encoding="utf-8")


def test_email_is_drafted_saved_and_can_be_written_again(
    env: tuple[TestClient, Settings, TrackerRepo],
) -> None:
    client, settings, repo = env
    app = repo.list_all()[0]
    assert app.id is not None
    page = client.get(f"/answers?app={app.id}&email=thank_you")
    assert 'value="thank_you" selected' in page.text
    form = {"app": str(app.id), "kind": "follow_up"}
    first = client.post("/answers/email", data=form)
    assert "Subject: Follow-up: Application for Data Analyst" in first.text and FACT in first.text
    assert 'id="ans-limit-q-1"' not in first.text  # email drafts have no character limit input
    client.post("/answers/email", data=form)
    store = AnswerSheetStore(Path(app.run_dir))
    assert [a.question for a in store.load().answers] == ["Follow-up email", "Follow-up email (2)"]
    client.post("/answers/regenerate", data={"app": str(app.id), "answer_id": "q-1"})
    again = store.get("q-1")
    assert again.email == "follow_up" and again.text.startswith("Subject: ")
    assert client.post("/answers/email", data={**form, "kind": "cold"}).status_code == 400

    ctx = McpContext(settings, llm=lambda _s: _answer_llm())
    draft = mcp_service.draft_email(ctx, app.id, "thank_you", notes="We spoke about retail reports")
    assert "Alex Morgan" not in draft.text and FACT in draft.text
    unsent = repo.add(Application(company="Neu AG", role="Analyst", job_id="", jd_hash="n"))
    with pytest.raises(ProfileValidationError, match="not sent yet"):
        mcp_service.draft_email(ctx, unsent.id or 0, "follow_up")
