from collections.abc import Iterator
from pathlib import Path

import pytest
from typer.testing import CliRunner

from tailrd.cli import app
from tailrd.config import get_settings
from tailrd.models.profile import Profile
from tailrd.profile.store import ProfileStore

ROOT = Path(__file__).parent.parent.parent
runner = CliRunner()


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    monkeypatch.setenv("TAILRD_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("TAILRD_OUTPUT_DIR", str(tmp_path / "out"))
    monkeypatch.setenv("TAILRD_LLM_PROVIDER", "fake")
    get_settings.cache_clear()
    yield tmp_path
    get_settings.cache_clear()


def test_apply_with_flags_and_personal_consent(home: Path) -> None:
    store = ProfileStore(home / "data" / "profile")
    sample = Profile.model_validate_json(
        (ROOT / "samples/profile.sample.json").read_text(encoding="utf-8")
    )
    sample.personal.birth_date = "1990-01-31"
    sample.personal.nationality = "deutsch"
    store.save(sample)
    job = ROOT / "samples" / "jd_de.txt"
    args = [
        "apply",
        str(job),
        "--no-ai",
        "--no-ask",
        "--lang",
        "de",
        "--date",
        "2026-11-07",
        "--personal",
        "birth_date",
    ]
    # one prompt remains: nationality is not named, so it is asked and refused by default
    result = runner.invoke(app, [*args, "--yes"])
    assert result.exit_code == 0, result.output
    assert (home / "out" / "Isarwerk-Software-GmbH" / "CV_Lena_Schneider.pdf").is_file()
    assert "Date line: München, 2026-11-07" in result.output

    again = runner.invoke(
        app, ["apply", str(job), "--no-ai", "--no-ask", "--lang", "de"], input="y\nn\nn\n"
    )
    assert (
        "Include your date of birth" in again.output and "Include your nationality" in again.output
    )


def test_apply_rejects_bad_flags_and_missing_profile(home: Path) -> None:
    job = str(ROOT / "samples" / "jd_en.txt")
    bad = runner.invoke(app, ["apply", job, "--lang", "fr"])
    assert bad.exit_code == 1 and "--lang must be" in bad.output
    none = runner.invoke(app, ["apply", job, "--no-ai"])
    assert none.exit_code == 1 and "No profile yet" in none.output
    ProfileStore(home / "data" / "profile").save(
        Profile.model_validate_json(
            (ROOT / "samples/profile.sample.json").read_text(encoding="utf-8")
        )
    )
    date = runner.invoke(app, ["apply", job, "--no-ai", "--date", "7th May"])
    assert date.exit_code == 1 and "2026-11-07" in date.output
    field = runner.invoke(app, ["apply", job, "--no-ai", "--personal", "shoe_size"])
    assert field.exit_code == 1 and "Unknown personal field" in field.output


def test_apply_continues_an_unfinished_job_by_its_draft_id(home: Path) -> None:
    from tailrd.jd.drafts import DraftRecord, DraftStore
    from tailrd.jd.extractor import extract_jd

    ProfileStore(home / "data" / "profile").save(
        Profile.model_validate_json(
            (ROOT / "samples/profile.sample.json").read_text(encoding="utf-8")
        )
    )
    result = extract_jd((ROOT / "samples" / "jd_en.txt").read_text(encoding="utf-8"), None)
    DraftStore(home / "data" / "drafts").save(
        DraftRecord(id="pastedjob1", source=result.source, result_jd=result.jd, jd=result.jd)
    )
    listed = runner.invoke(app, ["job", "open"])
    assert "pastedjob1" in listed.output and "pasted text" in listed.output

    unknown = runner.invoke(app, ["apply", "--draft", "nope123", "--no-ai"])
    assert unknown.exit_code != 0 and "tailrd job open" in unknown.output
    both = runner.invoke(app, ["apply", str(ROOT / "samples" / "jd_en.txt"), "--draft", "x"])
    assert both.exit_code != 0

    done = runner.invoke(
        app, ["apply", "--draft", "pastedjob1", "--no-ai", "--no-ask", "--yes", "--lang", "en"]
    )
    assert done.exit_code == 0, done.output
    assert "No unfinished jobs." in runner.invoke(app, ["job", "open"]).output


def test_apply_draft_does_not_ask_again_what_was_answered_for_that_job(home: Path) -> None:
    from datetime import date

    from tailrd.gaps.detector import detect_gaps
    from tailrd.jd.drafts import DraftRecord, DraftStore
    from tailrd.jd.extractor import extract_jd
    from tailrd.models.profile import AnswerRecord

    profile = Profile.model_validate_json(
        (ROOT / "samples/profile.sample.json").read_text(encoding="utf-8")
    )
    ProfileStore(home / "data" / "profile").save(profile)
    jd = extract_jd((ROOT / "samples" / "jd_en.txt").read_text(encoding="utf-8"), None).jd
    gaps = detect_gaps(profile, jd, {}, set(), date.today())
    assert len(gaps) >= 2, "the sample job must leave at least two questions open"
    first = gaps[0].question
    earlier = AnswerRecord(
        id="a1", question_key=first.key, question=first.text, answer="Yes", status="answered"
    )
    DraftStore(home / "data" / "drafts").save(
        DraftRecord(id="pastedjob2", source="rules", result_jd=jd, jd=jd, answers=[earlier])
    )
    done = runner.invoke(
        app, ["apply", "--draft", "pastedjob2", "--no-ai", "--lang", "en"], input="\n" * 40
    )
    assert done.exit_code == 0, done.output
    assert first.text not in done.output
    assert gaps[1].question.text in done.output


@pytest.mark.parametrize(
    "first_lines", ["Data Engineer at Sonar", "Data Engineer\nCompany: SonarSource GmbH"]
)
def test_apply_warns_about_an_earlier_application_before_any_ai_call(
    home: Path, monkeypatch: pytest.MonkeyPatch, first_lines: str
) -> None:
    from tailrd.llm.base import LlmRequest
    from tailrd.llm.fake import FakeLlmClient
    from tailrd.models.application import Application
    from tailrd.tracker.repo import TrackerRepo

    ProfileStore(home / "data" / "profile").save(
        Profile.model_validate_json(
            (ROOT / "samples/profile.sample.json").read_text(encoding="utf-8")
        )
    )
    TrackerRepo(home / "data" / "tailrd.db").add(
        Application(company="Sonar", role="SRE", job_id="1", jd_hash="h1", status="applied")
    )
    job = home / "job.txt"
    job.write_text(f"{first_lines}\n" + "We build pipelines in Python and SQL. " * 10, "utf-8")

    calls: list[LlmRequest] = []

    def answer(req: LlmRequest) -> str:
        calls.append(req)
        return "{}"

    monkeypatch.setattr("tailrd.cli_job.optional_llm", lambda _s: FakeLlmClient(answer))
    result = runner.invoke(app, ["apply", str(job)], input="n\n")
    assert result.exit_code == 0, result.output
    assert "Sonar (#1 SRE, status: applied)" in result.output
    assert calls == []


def test_job_letter_writes_only_the_letter(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from test_pipeline import fake_llm

    from tailrd.profile.rules import parse_with_rules

    cv_text = (ROOT / "tests/fixtures/cv_en.txt").read_text(encoding="utf-8")
    ProfileStore(home / "data" / "profile").save(parse_with_rules(cv_text))
    job = str(ROOT / "samples" / "jd_en.txt")
    first = runner.invoke(app, ["apply", job, "--no-ai", "--yes", "--no-docx"])
    assert first.exit_code == 0, first.output
    assert "NOT ready to send" in first.output and "tailrd job letter 1" in first.output
    staged = ["tracker", "stage-files", "1", "--text", "--dest", str(home / "stage")]
    monkeypatch.chdir(home)
    assert "only a plain template" in runner.invoke(app, staged).output
    no_ai = runner.invoke(app, ["job", "letter", "1", "--yes"])
    assert no_ai.exit_code == 1 and "needs an AI model" in no_ai.output
    monkeypatch.setattr("tailrd.cli_job.optional_llm", lambda _s: fake_llm())
    done = runner.invoke(app, ["job", "letter", "1", "--yes", "--no-docx"])
    assert done.exit_code == 0, done.output
    assert "CoverLetter_Alex_Morgan.pdf" in done.output and "Writing CV" not in done.output
    assert "only a plain template" not in runner.invoke(app, staged).output
