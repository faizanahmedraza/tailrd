"""Phase 13 end to end: the review panel in a real run, on both run engines, and as a CrewAI crew.

The CrewAI tests run only where `tailrd[crew]` is installed; elsewhere they are skipped.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from privacy_guard import LeakRecorder
from tailrd.config import Settings
from tailrd.errors import LlmUnavailableError
from tailrd.extras import is_installed
from tailrd.jd.extractor import extract_jd
from tailrd.llm.base import LlmRequest
from tailrd.llm.fake import FakeLlmClient
from tailrd.llm.payload import GuardedLlmClient, build_ledger
from tailrd.models.documents import ApplicationOptions
from tailrd.models.profile import Profile
from tailrd.paths import RAG_EVAL_DIR
from tailrd.pipeline import run_application, summarize_run
from tailrd.profile.store import ProfileStore
from tailrd.review.panel import CRITICS, run_panel

PROFILE = Profile.model_validate_json((RAG_EVAL_DIR / "profile.json").read_text(encoding="utf-8"))
JOB = (
    "Platform Engineer at Deichtor Cloud GmbH, Hamburg.\n\nWhat you will do:\n"
    "- Run containerised services with Docker and Kubernetes on AWS {not a template field}\n"
    "- Own our CI pipelines (GitLab CI) and automated tests\n\nRequirements:\n"
    "- 3+ years of experience operating Kubernetes\n- Experience with AWS and GitLab CI\n"
)
NOTE = {
    "where": "Experience",
    "issue": "The Kubernetes work is buried.",
    "suggestion": "Move it to the first bullet.",
    "rewrite": "Ran the services with Docker and Kubernetes on AWS.",
    "severity": "medium",
}
INVENTED = {**NOTE, "rewrite": "Cut cloud costs by 973 euros with Terraform.", "severity": "high"}


def settings_for(tmp: Path, **env: str) -> Settings:
    return Settings(  # type: ignore[call-arg]
        _env_file=None,
        TAILRD_LLM_PROVIDER="fake",
        TAILRD_DATA_DIR=str(tmp / "data"),
        TAILRD_OUTPUT_DIR=str(tmp / "out"),
        TAILRD_RAG_EMBEDDER="off",
        **env,
    )


def handler(req: LlmRequest) -> str:
    """Reviewers get notes; the writers get no answer, so the run uses its no-AI fallbacks."""
    if "<job_posting>" in req.user and "Review the application below" in req.user:
        return json.dumps({"notes": [NOTE, INVENTED]})
    raise LlmUnavailableError("The model is offline in this test.")


def options(review: bool) -> ApplicationOptions:
    return ApplicationOptions(
        language="en", layout="international_en", include_photo=False, include_signature=False,
        place="Hamburg", date=__import__("datetime").date(2026, 12, 3), export_docx=False,
        review_panel=review,
    )  # fmt: skip


needs_crew = pytest.mark.skipif(not is_installed("crew"), reason="tailrd[crew] is not installed")
needs_graph = pytest.mark.skipif(not is_installed("graph"), reason="tailrd[graph] is not installed")


@pytest.mark.usefixtures("no_network")
@pytest.mark.parametrize(
    ("engine", "panel"),
    [
        ("classic", "direct"),
        pytest.param("graph", "direct", marks=needs_graph),
        pytest.param("classic", "crew", marks=needs_crew),
        pytest.param("graph", "crew", marks=[needs_graph, needs_crew]),  # the browser is open
    ],
)
def test_the_panel_adds_notes_but_never_changes_a_score(
    tmp_path: Path, engine: str, panel: str
) -> None:
    jd = extract_jd(JOB, None).jd
    runs = {}
    for review in (False, True):
        s = settings_for(tmp_path / str(review), TAILRD_ENGINE=engine, TAILRD_REVIEW_ENGINE=panel)
        ProfileStore(s.profile_dir).save(PROFILE)
        llm = LeakRecorder(FakeLlmClient(handler), PROFILE)
        runs[review] = (run_application(s, PROFILE, jd, options(review), llm), llm, s)

    plain, _llm, _s = runs[False]
    reviewed, llm, s = runs[True]
    assert plain.reviews == {}
    assert reviewed.analyses == plain.analyses  # every score, reason and next step is identical
    review_calls = [r for r in llm.requests if "Review the application below" in r.user]
    assert len(review_calls) == len(CRITICS)

    notes = reviewed.reviews["en"]
    assert len(notes) == 2 * len(CRITICS)
    kept = [n for n in notes if n.rewrite]
    withheld = [n for n in notes if n.withheld]
    assert len(kept) == len(withheld) == len(CRITICS)
    assert "Terraform is not in your facts" in withheld[0].withheld

    report = (reviewed.files.archive_dir / "analysis.md").read_text(encoding="utf-8")
    assert "## Second opinions (AI, not scored)" in report
    assert "Cut cloud costs" not in report  # invented wording never reaches the report
    plain_report = (plain.files.archive_dir / "analysis.md").read_text(encoding="utf-8")
    assert "Second opinions" not in plain_report

    summary = summarize_run(reviewed, s, options(True))
    assert summary.ats_score == summarize_run(plain, s, options(False)).ats_score
    assert len(summary.second_opinions["en"]) == 2 * len(CRITICS)


# ---- CrewAI (only where tailrd[crew] is installed) -------------------------------------------


@needs_crew
def test_crew_run_goes_through_the_guard_with_sockets_blocked(
    tmp_path: Path, no_network: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    import os

    monkeypatch.setenv("CREWAI_STORAGE_DIR", f"tailrd-test-{tmp_path.name}")

    from tailrd.review.crew import QUIET_ENV

    jd = extract_jd(JOB, None).jd
    s = settings_for(tmp_path, TAILRD_REVIEW_ENGINE="crew")
    recorder = LeakRecorder(FakeLlmClient(handler), PROFILE)
    guarded = GuardedLlmClient(recorder, PROFILE)
    from tailrd.models.documents import CvContent
    from tailrd.review.panel import ReviewInput

    cv = CvContent(language="en", summary="Platform engineer who runs containerised services.")
    inp = ReviewInput("en", cv, None, jd)
    result = run_panel(s, guarded, build_ledger(PROFILE), [inp])

    assert result.engine == "crew" and not result.warnings
    assert len(recorder.requests) == len(CRITICS)  # one call per agent, all through the guard
    assert all("Review the application below" in r.user for r in recorder.requests)
    assert {n.critic for n in result.notes["en"]} == {c.name for c in CRITICS}
    assert sum(1 for n in result.notes["en"] if n.withheld) == len(CRITICS)
    assert all(os.environ[k] == v for k, v in QUIET_ENV.items())
    assert no_network == []  # no telemetry or tracing attempt, not even a swallowed one

    from crewai.utilities.task_output_storage_handler import TaskOutputStorageHandler

    assert TaskOutputStorageHandler().load() in (None, [])  # no application text left on disk


@needs_crew
def test_crew_never_sends_personal_data(tmp_path: Path, no_network: list[str]) -> None:
    from tailrd.models.documents import CvContent
    from tailrd.review.panel import ReviewInput

    inner = FakeLlmClient(handler)
    s = settings_for(tmp_path, TAILRD_REVIEW_ENGINE="crew")
    cv = CvContent(language="en", summary=f"Reach me at {PROFILE.contact.email}.")
    result = run_panel(
        s, GuardedLlmClient(inner, PROFILE), build_ledger(PROFILE),
        [ReviewInput("en", cv, None, extract_jd(JOB, None).jd)],
    )  # fmt: skip
    assert inner.requests == []
    assert result.notes == {} and result.warnings
    assert no_network == []
