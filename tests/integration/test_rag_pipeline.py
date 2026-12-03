"""Phase 11 end to end: fact selection in a real run, the preview, the report, and answer reuse."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from privacy_guard import LeakRecorder
from tailrd.api.main import create_app
from tailrd.apply import build_preview
from tailrd.config import Settings
from tailrd.errors import LlmUnavailableError
from tailrd.jd.extractor import extract_jd
from tailrd.llm.base import LlmRequest
from tailrd.llm.fake import FakeLlmClient
from tailrd.models.documents import ApplicationOptions
from tailrd.models.profile import Profile
from tailrd.paths import RAG_EVAL_DIR
from tailrd.pipeline import run_application
from tailrd.profile.rules import parse_with_rules
from tailrd.profile.store import ProfileStore
from tailrd.rag.evidence import make_selector

ROOT = Path(__file__).resolve().parents[2]
PROFILE = Profile.model_validate_json((RAG_EVAL_DIR / "profile.json").read_text(encoding="utf-8"))
JOB = (
    "Platform Engineer at Deichtor Cloud GmbH, Hamburg.\n\nWhat you will do:\n"
    "- Run containerised services with Docker and Kubernetes on AWS\n"
    "- Own our CI pipelines (GitLab CI) and automated tests\n\nRequirements:\n"
    "- 3+ years of experience operating Kubernetes\n- Experience with AWS and GitLab CI\n"
)


def settings_for(tmp: Path, **env: str) -> Settings:
    return Settings(  # type: ignore[call-arg]
        _env_file=None,
        TAILRD_LLM_PROVIDER="fake",
        TAILRD_DATA_DIR=str(tmp / "data"),
        TAILRD_OUTPUT_DIR=str(tmp / "out"),
        TAILRD_RAG_EMBEDDER="off",
        **env,
    )


def down(_req: LlmRequest) -> str:
    raise LlmUnavailableError("The model is offline in this test.")


def options() -> ApplicationOptions:
    return ApplicationOptions(
        language="en", layout="international_en", include_photo=False, include_signature=False,
        place="Hamburg", date=date(2026, 12, 3), export_docx=False,
    )  # fmt: skip


@pytest.mark.usefixtures("no_network")
def test_only_relevant_facts_are_sent_and_the_preview_matches(tmp_path: Path) -> None:
    settings = settings_for(tmp_path, TAILRD_RAG_BUDGET_CHARS="1400")
    store = ProfileStore(settings.profile_dir)
    store.save(PROFILE)
    jd = extract_jd(JOB, None).jd
    llm = LeakRecorder(FakeLlmClient(down), PROFILE)

    result = run_application(settings, PROFILE, jd, options(), llm)

    cv_request = llm.requests[0]
    _text, preview = build_preview(
        PROFILE, jd, options(), [], make_selector(settings, PROFILE, store)
    )
    assert cv_request.user == preview[0].user  # the preview is exactly what was sent
    assert "Betrieb der Dienste mit Docker und Kubernetes auf AWS." in cv_request.user
    assert (
        "Prepared coffee drinks" not in cv_request.user
        or "Planned weekly shifts" not in cv_request.user
    )
    assert any("were not sent" in w for w in result.warnings)
    report = (result.files.archive_dir / "analysis.md").read_text(encoding="utf-8")
    assert "were not sent" in report

    # Without a budget every fact is sent, and the scores are the same.
    full = settings_for(tmp_path / "full")
    ProfileStore(full.profile_dir).save(PROFILE)
    llm_full = LeakRecorder(FakeLlmClient(down), PROFILE)
    full_result = run_application(full, PROFILE, jd, options(), llm_full)
    assert "Prepared coffee drinks" in llm_full.requests[0].user
    assert not any("were not sent" in w for w in full_result.warnings)
    assert full_result.analyses["en"].ats.score == result.analyses["en"].ats.score


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    settings = settings_for(tmp_path)
    ProfileStore(settings.profile_dir).save(
        parse_with_rules((ROOT / "tests/fixtures/cv_de.txt").read_text(encoding="utf-8"))
    )
    with TestClient(create_app(settings), follow_redirects=True) as c:
        c.headers["x-tailrd-token"] = c.app.state.token  # type: ignore[attr-defined]
        yield c


def test_review_page_offers_an_earlier_answer_but_does_not_fill_it(client: TestClient) -> None:
    de = (ROOT / "samples/jd_de.txt").read_text(encoding="utf-8")
    r = client.post("/jobs/analyze", data={"text": de})
    sid = str(r.url).rsplit("/", 1)[-1]
    client.post(
        f"/jobs/{sid}/answers",
        data={"answer_0": "", "skip_0": "1", "answer_1": "", "skip_1": "1",
              "answer_2": "Maintained a tool for 30 colleagues"},
    )  # fmt: skip
    again = client.post("/jobs/analyze", data={"text": de.replace("IW-2026-118", "IW-2026-999")})
    assert "You answered a similar question before" in again.text
    assert 'data-use-answer="Maintained a tool for 30 colleagues"' in again.text
    assert ">Maintained a tool for 30 colleagues</textarea>" not in again.text  # not pre-filled
