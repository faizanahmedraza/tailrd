from collections.abc import Iterator
from pathlib import Path

import pytest
from typer.testing import CliRunner

from tailrd.cli import app
from tailrd.config import get_settings
from tailrd.profile.answers import AnswersLog

FIX = Path(__file__).parent.parent / "fixtures"
runner = CliRunner()


@pytest.fixture(autouse=True)
def isolated_data(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    monkeypatch.setenv("TAILRD_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("TAILRD_LLM_PROVIDER", "fake")
    get_settings.cache_clear()
    yield tmp_path / "data"
    get_settings.cache_clear()


def run(*args: str, input: str | None = None):  # type: ignore[no-untyped-def]
    return runner.invoke(app, list(args), input=input)


def test_import_show_set_delete_wipe(isolated_data: Path) -> None:
    cv = str(FIX / "cv_en.txt")
    r = run("profile", "import", cv, "-y")
    assert r.exit_code == 0, r.output
    assert (isolated_data / "profile" / "profile.json").is_file()
    assert (isolated_data / "profile" / "source" / "cv_en.txt").is_file()

    r = run("profile", "show")
    assert "Alex Morgan" in r.output and "BrightMart Ltd" in r.output

    r = run("profile", "set", "contact.phone", "+44 1", "-y")
    assert r.exit_code == 0 and "~ contact.phone" in r.output

    r = run("profile", "add", "skills", '{"name": "Rust"}', "-y")
    assert r.exit_code == 0 and "+ skills[Rust].name" in r.output

    r = run("profile", "delete", "experience[exp-2]", "-y")
    assert r.exit_code == 0 and "- experience[exp-2]" in r.output

    r = run("profile", "show", "--json")
    assert '"+44 1"' in r.output and "Northfield" not in r.output

    r = run("profile", "wipe", input="no\n")
    assert r.exit_code == 1 and (isolated_data / "profile" / "profile.json").exists()
    r = run("profile", "wipe", input="DELETE\n")
    assert r.exit_code == 0
    assert not (isolated_data / "profile" / "profile.json").exists()
    assert not (isolated_data / "profile" / "source").exists()


def test_import_asks_for_confirmation(isolated_data: Path) -> None:
    r = run("profile", "import", str(FIX / "cv_de.txt"), input="n\n")
    assert r.exit_code == 1 and "Nothing was changed" in r.output
    assert not (isolated_data / "profile" / "profile.json").exists()


def test_reimport_shows_diff_and_never_overwrites_silently(isolated_data: Path) -> None:
    run("profile", "import", str(FIX / "cv_en.txt"), "-y")
    r = run("profile", "import", str(FIX / "cv_de.txt"), input="y\nn\n")
    assert r.exit_code == 1 and "~ contact.full_name" in r.output
    r = run("profile", "show")
    assert "Alex Morgan" in r.output


def test_reimport_can_go_into_a_new_profile(isolated_data: Path) -> None:
    run("profile", "import", str(FIX / "cv_en.txt"), "-y")
    r = run("profile", "import", str(FIX / "cv_de.txt"), input="n\nGerman roles\ny\nn\n")
    assert r.exit_code == 0 and "new profile" in r.output, r.output
    assert "Lena Schneider" in run("profile", "show").output
    run("profile", "use", "default", "--profile-only")
    assert "Alex Morgan" in run("profile", "show").output


def test_new_profile_flag_needs_no_questions_with_yes(isolated_data: Path) -> None:
    run("profile", "import", str(FIX / "cv_en.txt"), "-y")
    r = run("profile", "import", str(FIX / "cv_de.txt"), "-y", "--new-profile", "Second")
    assert r.exit_code == 0 and "Second" in r.output, r.output
    assert "Lena Schneider" in run("profile", "show").output


def test_errors_are_plain(isolated_data: Path) -> None:
    r = run("profile", "show")
    assert r.exit_code == 1 and "No profile yet" in r.output
    r = run("profile", "import", str(isolated_data / "missing.pdf"))
    assert r.exit_code == 1 and "File not found" in r.output


def test_paste_import(isolated_data: Path) -> None:
    text = (FIX / "cv_de.txt").read_text(encoding="utf-8")
    r = run("profile", "import", "--paste", "-y", input=text)
    assert r.exit_code == 0, r.output
    assert "Lena Schneider" in run("profile", "show").output


def test_forget_answers(isolated_data: Path) -> None:
    assert run("profile", "import", str(FIX / "cv_en.txt"), "-y").exit_code == 0
    log = AnswersLog(isolated_data / "profile" / "answers.json")
    log.record("rust", "Rust?", "One year", save_to_profile=True)
    log.record("temp", "Only for one job?", "Yes")  # not saved, so it has no number
    log.record("excel", "Excel?", "Five years", save_to_profile=True)
    log.record("rust", "Rust?", "Two years", save_to_profile=True)

    r = run("profile", "forget-answers", "ans-1", "ans-9", "-y")
    assert r.exit_code != 0 and "ans-9" in r.output and len(log.load()) == 4
    assert run("profile", "forget-answers", "ans-1", input="n\n").exit_code == 1
    assert len(log.load()) == 4

    r = run("profile", "forget-answers", "ans-1", "-y")
    assert r.exit_code == 0 and "Rust?" in r.output
    assert [a.question_key for a in log.load()] == ["temp", "excel"]
