"""Phase 12: the LangGraph engine gives the same result as the classic loop, and the checkpointed
job flow pauses for the user, survives a restart between steps and stores no document bytes."""

from __future__ import annotations

import json
import sqlite3
from datetime import date, datetime
from pathlib import Path

import pytest

pytest.importorskip("langgraph")

from privacy_guard import LeakRecorder
from tailrd import extras
from tailrd.config import Settings
from tailrd.errors import ConfigError, LlmUnavailableError
from tailrd.gaps.service import AnswerChoice
from tailrd.graph.flow import FlowContext, JobFlow, allowed_types, mermaid
from tailrd.jd.drafts import DraftRecord, DraftStore
from tailrd.jd.extractor import extract_jd
from tailrd.llm.base import LlmRequest
from tailrd.llm.fake import FakeLlmClient
from tailrd.models.documents import ApplicationOptions
from tailrd.models.profile import Profile
from tailrd.paths import RAG_EVAL_DIR
from tailrd.pipeline import RunResult, engine_for, run_application
from tailrd.profile.rules import parse_with_rules
from tailrd.profile.store import ProfileStore

ROOT = Path(__file__).resolve().parents[2]
PROFILE = Profile.model_validate_json((RAG_EVAL_DIR / "profile.json").read_text(encoding="utf-8"))
CLOCK = datetime(2026, 12, 3, 10, 0, 0)
JOB = (
    "Senior Data Analyst (m/f/d) at Elbufer Retail GmbH, Hamburg.\n\nYour tasks:\n"
    "- Build dashboards in Power BI for store and regional managers\n"
    "- Model data in our dbt / Snowflake data warehouse\n\nRequirements:\n"
    "- At least 3 years of experience in data analytics\n- Strong SQL and Python (pandas)\n"
)


def draft(bullet: str) -> str:
    return json.dumps(
        {
            "summary": "Data engineer with dashboards and data warehouse experience.",
            "summary_sources": ["summary"],
            "experience": [
                {"id": "exp-1", "relevance": 0.9, "bullets": [
                    {"text": bullet, "source_ids": ["exp-1.b2"]},
                    {"text": "Built dbt models and a Snowflake data warehouse for retail sales reporting.",
                     "source_ids": ["exp-1.b1"]}]},
                {"id": "exp-2", "relevance": 0.4, "bullets": [
                    {"text": "Optimierung von PostgreSQL-Abfragen durch Indexierung.", "source_ids": ["exp-2.b4"]}]},
            ],
            "skills": ["Power BI", "SQL", "dbt", "Python"],
        }
    )  # fmt: skip


def handler(req: LlmRequest) -> str:
    """CV: first an unsupported number (400), then the true one after the repair request.
    Letters: the model is offline, so the template letter is used."""
    if "Candidate facts" not in req.user or "letter" in req.system.lower()[:400]:
        raise LlmUnavailableError("offline in this test")
    if "previous answer contained claims" in req.user:
        return draft("Designed Power BI dashboards used by 40 regional managers.")
    return draft("Designed Power BI dashboards used by 400 regional managers.")


def settings_for(tmp: Path, engine: str) -> Settings:
    return Settings(  # type: ignore[call-arg]
        _env_file=None, TAILRD_ENGINE=engine, TAILRD_LLM_PROVIDER="fake",
        TAILRD_DATA_DIR=str(tmp / "data"), TAILRD_OUTPUT_DIR=str(tmp / "out"),
        TAILRD_RAG_EMBEDDER="off",
    )  # fmt: skip


def run(tmp: Path, engine: str) -> tuple[RunResult, LeakRecorder]:
    settings = settings_for(tmp, engine)
    ProfileStore(settings.profile_dir).save(PROFILE)
    llm = LeakRecorder(FakeLlmClient(handler), PROFILE)
    options = ApplicationOptions(
        language="both", layout="international_en", include_photo=False,
        include_signature=False, place="Hamburg", date=date(2026, 12, 3), export_docx=False,
    )  # fmt: skip
    jd = extract_jd(JOB, None).jd
    steps: list[str] = []
    result = run_application(
        settings, PROFILE, jd, options, llm, now=lambda: CLOCK, on_progress=steps.append
    )
    result.warnings.append("progress: " + " | ".join(steps))
    return result, llm


@pytest.mark.usefixtures("no_network")
def test_graph_engine_matches_the_classic_loop_including_repairs(tmp_path: Path) -> None:
    classic, classic_llm = run(tmp_path / "c", "classic")
    graph, graph_llm = run(tmp_path / "g", "graph")

    assert [r.cv.repaired for r in graph.runs] == [1, 1]  # the repair edge ran for DE and EN
    assert [r.cv.repaired for r in classic.runs] == [1, 1]
    assert [q.user for q in graph_llm.requests] == [q.user for q in classic_llm.requests]
    assert graph.warnings == classic.warnings
    assert graph.analyses == classic.analyses
    for g, c in zip(graph.runs, classic.runs, strict=True):
        assert g.lang == c.lang
        assert g.cv_fit.content == c.cv_fit.content
        assert g.cv_fit.font_pt == c.cv_fit.font_pt
        assert (g.letter_fit and g.letter_fit.content) == (c.letter_fit and c.letter_fit.content)
        assert g.cv_pdf.pages == c.cv_pdf.pages
    assert [p.name for p in graph.files.archive] == [p.name for p in classic.files.archive]
    assert "used by 400" not in json.dumps(graph.runs[0].cv_fit.content.model_dump(mode="json"))


def test_engine_selection(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert engine_for(settings_for(tmp_path, "classic")) == "classic"
    assert engine_for(settings_for(tmp_path, "graph")) == "graph"
    assert engine_for(settings_for(tmp_path, "auto")) == "graph"
    monkeypatch.setattr(extras, "_importable", lambda _m: False)
    assert engine_for(settings_for(tmp_path, "auto")) == "classic"
    with pytest.raises(ConfigError):
        engine_for(settings_for(tmp_path, "graph"))


def flow_for(settings: Settings) -> JobFlow:
    """A new JobFlow on its own database connection: what a restarted process would build."""
    return JobFlow(FlowContext(settings, llm=lambda _s: None, today=lambda: date(2026, 12, 3)))


@pytest.mark.usefixtures("no_network")
def test_flow_pauses_for_answers_and_resumes_after_restarts(tmp_path: Path) -> None:
    settings = settings_for(tmp_path, "graph")
    store = ProfileStore(settings.profile_dir)
    store.save(parse_with_rules((ROOT / "tests/fixtures/cv_en.txt").read_text(encoding="utf-8")))
    jd = extract_jd((ROOT / "samples/jd_en.txt").read_text(encoding="utf-8"), None).jd
    drafts = DraftStore(settings.data_dir / "drafts")
    drafts.save(DraftRecord(id="draft-0001", source="rules", result_jd=jd, jd=jd))

    first = flow_for(settings).start("draft-0001")
    assert first.waiting_for == "questions" and first.questions

    again = flow_for(settings).status("draft-0001")  # "restart": the pause is still there
    assert again is not None and again.waiting_for == "questions"
    key = first.questions[0].key
    answered = flow_for(settings).answer(
        "draft-0001", [AnswerChoice(key, "Two years", skip=False, save=False)]
    )
    assert answered.waiting_for == "options"
    assert [r.question_key for r in answered.recorded] == [key]
    record = drafts.load("draft-0001")
    assert (
        record is not None and record.step == "options" and record.answers[0].answer == "Two years"
    )

    options = ApplicationOptions(
        language="en", layout="ats_safe", include_photo=False, include_signature=False,
        place="London", date=date(2026, 12, 3), export_docx=False,
    )  # fmt: skip
    done = flow_for(settings).generate("draft-0001", options, use_ai=False)
    assert done.waiting_for is None and done.summary is not None
    assert done.summary.application_id is not None
    assert {(d.kind, d.language) for d in done.summary.documents} == {
        ("cv", "en"),
        ("letter", "en"),
    }
    record = drafts.load("draft-0001")
    assert record is not None and record.generated

    with sqlite3.connect(settings.data_dir / "graph.db") as conn:
        blobs = [row[0] for row in conn.execute("SELECT checkpoint FROM checkpoints")]
    assert blobs and not any(b"%PDF" in bytes(b) for b in blobs)  # no document bytes stored

    rerun = flow_for(settings).start("draft-0001", restart=True)
    assert rerun.waiting_for in ("questions", "options")  # a new run starts from the draft


def test_checkpoint_allow_list_and_diagram() -> None:
    allowed = dict(allowed_types())
    assert allowed["tailrd.graph.flow"] == "FlowState"
    assert ("tailrd.models.gaps", "Gap") in allowed_types()
    assert ("tailrd.models.documents", "RunSummary") in allowed_types()
    diagram = mermaid()
    for node in ("ask_questions", "choose_options", "repair_cv", "finish_language"):
        assert node in diagram
