from collections.abc import Iterator
from pathlib import Path

import pytest
from typer.testing import CliRunner

from tailrd.cli import app
from tailrd.config import get_settings

ROOT = Path(__file__).parent.parent.parent
runner = CliRunner()


@pytest.fixture(autouse=True)
def isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    monkeypatch.setenv("TAILRD_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("TAILRD_LLM_PROVIDER", "fake")
    get_settings.cache_clear()
    yield tmp_path / "data"
    get_settings.cache_clear()


def run(*args: str, input: str | None = None):  # type: ignore[no-untyped-def]
    return runner.invoke(app, list(args), input=input)


def import_profile() -> None:
    assert run("profile", "import", str(ROOT / "tests/fixtures/cv_de.txt"), "-y").exit_code == 0


def test_analyse_shows_job_and_asks_questions(isolated: Path) -> None:
    import_profile()
    jd = str(ROOT / "samples/jd_de.txt")
    # permit: answer + save, kubernetes: skip, metric: answer without saving
    answers = "EU citizen\ny\n\nMaintained a tool for 30 colleagues\nn\n"
    r = run("job", "analyse", jd, input=answers)
    assert r.exit_code == 0, r.output
    assert "Isarwerk Software GmbH" in r.output and "IW-2026-118" in r.output
    assert "Language:  DE" in r.output and "the job asks for no photo" in r.output
    assert "3 questions" in r.output and "(nice to have)" in r.output
    assert "Saved 2 answers, 1 skipped." in r.output
    assert "EU citizen" in (isolated / "profile" / "profile.json").read_text(encoding="utf-8")

    again = run("job", "analyse", jd, input="\n")
    # The saved answer and the skip are remembered; the unsaved metric answer is asked again.
    assert "1 questions" in again.output and "number for your impact" in again.output


def test_analyse_needs_a_profile_and_a_source(isolated: Path) -> None:
    r = run("job", "analyse", str(ROOT / "samples/jd_en.txt"))
    assert r.exit_code == 1 and "No profile yet" in r.output
    r = run("job", "analyse")
    assert r.exit_code == 1 and "Paste the job description" in r.output


def test_missing_company_is_asked(isolated: Path) -> None:
    import_profile()
    text = "Data Analyst\n\nWhat you will do\n- Build dashboards for our clients and analyse sales data every week.\n- Write SQL.\n"
    r = run("job", "analyse", "--paste", "--no-ask", input=text + "\nAcme Ltd\n")
    assert r.exit_code == 0, r.output
    assert "Company:   Acme Ltd" in r.output and "(generated)" in r.output


def test_url_failures_are_plain(isolated: Path) -> None:
    r = run("job", "analyse", "--url", "http://127.0.0.1/admin")
    assert r.exit_code == 1 and "only opens public websites" in r.output
