import json
from pathlib import Path
from unittest import mock

import pytest

from tailrd.errors import ProfileValidationError
from tailrd.models.profile import Profile
from tailrd.profile.rules import parse_with_rules
from tailrd.profile.store import ProfileStore

CV = (Path(__file__).parent.parent / "fixtures" / "cv_de.txt").read_text(encoding="utf-8")


def test_save_load_round_trip_and_readable(tmp_path: Path) -> None:
    store = ProfileStore(tmp_path / "profile")
    assert store.load() is None
    profile = parse_with_rules(CV)
    store.save(profile)
    text = store.profile_path.read_text(encoding="utf-8")
    assert "\n  " in text  # indented
    assert "Lindenstraße" in text and "\\u00" not in text  # real UTF-8, not escapes
    loaded = store.load()
    assert loaded is not None and loaded.contact.full_name == "Lena Schneider"
    assert len(loaded.experience) == 2


def test_failed_write_keeps_old_file(tmp_path: Path) -> None:
    store = ProfileStore(tmp_path)
    store.save(Profile(summary="old"))
    with (
        mock.patch("tailrd.fsutil.Path.replace", side_effect=OSError("disk full")),
        pytest.raises(OSError),
    ):
        store.save(Profile(summary="new"))
    loaded = store.load()
    assert loaded is not None and loaded.summary == "old"
    assert [p.name for p in tmp_path.iterdir()] == ["profile.json"]  # no temp leftovers


def test_source_keeps_sanitised_name(tmp_path: Path) -> None:
    store = ProfileStore(tmp_path)
    path = store.save_source(b"data", "../../My CV (final)!.PDF")
    assert path.parent == store.source_dir
    assert path.name == "My-CV-final.pdf"
    assert path.read_bytes() == b"data"


def test_corrupt_profile_gives_clear_error(tmp_path: Path) -> None:
    store = ProfileStore(tmp_path)
    store.profile_path.write_text("{not json", encoding="utf-8")
    with pytest.raises(ProfileValidationError):
        store.load()
    store.profile_path.write_text(json.dumps({"unknown": 1}), encoding="utf-8")
    with pytest.raises(ProfileValidationError):
        store.load()


def test_wipe_needs_confirmation_and_removes_everything(tmp_path: Path) -> None:
    store = ProfileStore(tmp_path)
    store.save(Profile())
    store.save_source(b"x", "cv.txt")
    store.assets_dir.mkdir()
    (store.assets_dir / "photo.jpg").write_bytes(b"x")
    store.answers_path.write_text("[]", encoding="utf-8")
    with pytest.raises(ProfileValidationError):
        store.wipe(confirm=False)
    assert store.exists()
    store.wipe(confirm=True)
    assert not store.exists()
    assert not store.source_dir.exists() and not store.assets_dir.exists()
    assert not store.answers_path.exists()
