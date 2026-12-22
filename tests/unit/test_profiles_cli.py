from collections.abc import Iterator
from pathlib import Path

import pytest
from typer.testing import CliRunner

from tailrd.cli import app
from tailrd.config import get_settings
from tailrd.models.profile import Contact, Profile
from tailrd.profile.registry import ProfileRegistry
from tailrd.profile.store import ProfileStore

runner = CliRunner()


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    monkeypatch.setenv("TAILRD_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("TAILRD_LLM_PROVIDER", "fake")
    get_settings.cache_clear()
    yield tmp_path
    get_settings.cache_clear()


def test_list_new_use_and_delete(home: Path) -> None:
    out = runner.invoke(app, ["profile", "list"]).output
    assert "* default" in out and "My profile" in out

    ProfileStore(home / "data" / "profile").save(Profile(contact=Contact(full_name="Main Person")))
    made = runner.invoke(app, ["profile", "new", "Data roles", "--copy"], input="n\n")
    assert made.exit_code == 0 and "switched to it" in made.output
    listing = runner.invoke(app, ["profile", "list"]).output
    assert "* data-roles" in listing and "  default" in listing
    shown = runner.invoke(app, ["profile", "show"]).output
    assert "Main Person" in shown  # the copy carries the data

    asked = runner.invoke(app, ["profile", "use", "default"], input="y\n")
    assert asked.exit_code == 0 and "Complete switch" in asked.output
    assert ProfileRegistry(home / "data").separate
    unanswered = runner.invoke(app, ["profile", "use", "data-roles"])
    assert unanswered.exit_code == 1 and ProfileRegistry(home / "data").active_id == "default"
    assert runner.invoke(app, ["profile", "use", "default", "--profile-only"]).exit_code == 0
    assert not ProfileRegistry(home / "data").separate
    assert "* default" in runner.invoke(app, ["profile", "list"]).output
    bad = runner.invoke(app, ["profile", "use", "nope"])
    assert bad.exit_code == 1 and "does not exist" in bad.output

    refused = runner.invoke(app, ["profile", "remove", "data-roles"], input="n\n")
    assert "data-roles" in runner.invoke(app, ["profile", "list"]).output and refused.exit_code == 0
    done = runner.invoke(app, ["profile", "remove", "data-roles", "--yes"])
    assert (
        done.exit_code == 0 and "data-roles" not in runner.invoke(app, ["profile", "list"]).output
    )
    last = runner.invoke(app, ["profile", "remove", "default", "--yes"])
    assert last.exit_code == 1 and "at least one" in last.output
