from pathlib import Path

import pytest

from tailrd.config import Settings
from tailrd.errors import ProfileValidationError
from tailrd.models.profile import Profile
from tailrd.profile.diff import diff_profiles
from tailrd.profile.edit import add_item, delete_value, set_value
from tailrd.profile.rules import parse_with_rules
from tailrd.profile.service import ProfileService
from tailrd.profile.store import ProfileStore

FIX = Path(__file__).parent.parent / "fixtures"


def profile(name: str = "cv_en.txt") -> Profile:
    return parse_with_rules((FIX / name).read_text(encoding="utf-8"))


def test_diff_added_removed_changed() -> None:
    old = profile()
    new = set_value(old, "extras.notice_period", "3 months")
    new = set_value(new, "contact.phone", "+44 1")
    new = delete_value(new, "skills[dbt]")
    kinds = {c.path: c.kind for c in diff_profiles(old, new)}
    assert kinds["extras.notice_period"] == "added"
    assert kinds["contact.phone"] == "changed"
    assert kinds["skills[dbt].name"] == "removed"
    assert diff_profiles(old, old) == []


def test_diff_with_no_existing_profile_is_all_added() -> None:
    changes = diff_profiles(None, profile())
    assert changes and all(c.kind == "added" for c in changes)


def test_diff_nested_lists_by_id() -> None:
    old = profile()
    new = set_value(old, "experience[exp-2].company", "Other Corp")
    changes = diff_profiles(old, new)
    assert [(c.path, c.old, c.new) for c in changes] == [
        ("experience[exp-2].company", "Northfield Logistics", "Other Corp")
    ]


def test_set_delete_add() -> None:
    p = profile()
    assert set_value(p, "contact.email", "new@example.com").contact.email == "new@example.com"
    assert set_value(p, "experience[exp-1].start.year", "2021").experience[0].start.year == 2021
    assert set_value(p, "personal.birth_date", "1990-01-31").personal.birth_date is not None
    assert set_value(p, "interests", '["Chess", "Hiking"]').interests == ["Chess", "Hiking"]
    assert len(delete_value(p, "experience[exp-1]").experience) == 1
    assert delete_value(p, "summary").summary is None
    added = add_item(p, "experience", {"company": "New", "title": "T", "start": {"year": 2024}})
    assert added.experience[-1].id == "exp-3"
    assert add_item(p, "interests", "Chess").interests[-1] == "Chess"


def test_edit_errors_are_clear() -> None:
    p = profile()
    for bad in ("contact.nope", "experience[exp-9].company", "x y", ""):
        with pytest.raises(ProfileValidationError):
            set_value(p, bad, "v")
    with pytest.raises(ProfileValidationError, match=r"start\.year"):
        set_value(p, "experience[exp-1].start.year", "1800")
    with pytest.raises(ProfileValidationError):
        add_item(p, "summary", "x")


def test_commit_requires_confirmation_to_overwrite(tmp_path: Path) -> None:
    settings = Settings(_env_file=None)  # type: ignore[call-arg]
    svc = ProfileService(ProfileStore(tmp_path), settings)
    first = profile()
    assert svc.commit(first, confirm=False)  # nothing to overwrite yet
    changed = set_value(first, "contact.phone", "+44 1")
    assert [c.path for c in svc.propose(changed)] == ["contact.phone"]
    with pytest.raises(ProfileValidationError, match="confirmation"):
        svc.commit(changed, confirm=False)
    loaded = svc.store.load()
    assert loaded is not None and loaded.contact.phone == "+44 7700 900123"
    svc.commit(changed, confirm=True)
    loaded = svc.store.load()
    assert loaded is not None and loaded.contact.phone == "+44 1"
    assert svc.commit(changed, confirm=False) == []  # no changes, nothing to confirm


def test_parse_pasted_keeps_source(tmp_path: Path) -> None:
    svc = ProfileService(ProfileStore(tmp_path), Settings(_env_file=None))  # type: ignore[call-arg]
    result = svc.parse_pasted((FIX / "cv_de.txt").read_text(encoding="utf-8"), None)
    assert result.profile.contact.full_name == "Lena Schneider"
    assert (tmp_path / "source" / "pasted-cv.txt").is_file()
    with pytest.raises(ProfileValidationError):
        svc.parse_pasted("too short", None)
