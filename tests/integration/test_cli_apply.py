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


def test_demo_writes_both_sets_and_shows_the_report(home: Path) -> None:
    result = runner.invoke(app, ["demo", "--no-ai"])
    assert result.exit_code == 0, result.output
    out = home / "out" / "demo"
    names = {p.name for p in (out / "Isarwerk-Software-GmbH").glob("*.pdf")}
    assert names == {
        "CV_Lena_Schneider_DE.pdf",
        "CV_Lena_Schneider_EN.pdf",
        "CoverLetter_Lena_Schneider_DE.pdf",
        "CoverLetter_Lena_Schneider_EN.pdf",
    }
    assert "Apply recommendation" in result.output and "ATS score" in result.output
    assert "Interview chance" in result.output and "an estimate" in result.output
    assert list((out / "Isarwerk-Software-GmbH").glob("*/analysis*.md"))
    assert not (home / "data" / "profile" / "answers.json").exists()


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
