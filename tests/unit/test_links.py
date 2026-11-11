from pathlib import Path

import pytest

from tailrd.errors import ProfileValidationError
from tailrd.output.links import link_run_folder
from tailrd.settings_store import update_env_file


def run_dir(tmp_path: Path) -> Path:
    target = tmp_path / "out" / "Acme-Ltd" / "J1_20261107-140509"
    target.mkdir(parents=True)
    return target


def test_empty_setting_means_no_link(tmp_path: Path) -> None:
    res = link_run_folder("  ", run_dir(tmp_path))
    assert res.link is None and res.warning is None


def test_link_points_at_the_run_folder_and_is_replaced_on_rerun(tmp_path: Path) -> None:
    target = run_dir(tmp_path)
    first = link_run_folder(str(tmp_path / "links"), target)
    if first.link is None:  # no rights to make links on this machine
        assert first.warning and "Could not create a link" in first.warning
        return
    assert first.link.is_symlink() and first.link.resolve() == target.resolve()
    assert first.link.name == "Acme-Ltd_J1_20261107-140509"
    again = link_run_folder(str(tmp_path / "links"), target)
    assert again.link == first.link


def test_existing_real_folder_is_never_replaced(tmp_path: Path) -> None:
    target = run_dir(tmp_path)
    (tmp_path / "links" / "Acme-Ltd_J1_20261107-140509").mkdir(parents=True)
    res = link_run_folder(str(tmp_path / "links"), target)
    assert res.link is None and res.warning and "already exists" in res.warning


def test_unusable_folder_gives_a_warning_not_an_error(tmp_path: Path) -> None:
    blocker = tmp_path / "file.txt"
    blocker.write_text("x", encoding="utf-8")
    res = link_run_folder(str(blocker / "sub"), run_dir(tmp_path))
    assert res.link is None and res.warning


def test_env_accepts_paths_with_spaces_and_rejects_unsafe_ones(tmp_path: Path) -> None:
    env = tmp_path / ".env"
    update_env_file(env, {"TAILRD_LINK_DIR": "/mnt/c/Users/Jane Doe/Documents/Applications"})
    assert "TAILRD_LINK_DIR=/mnt/c/Users/Jane Doe/Documents/Applications" in env.read_text(
        encoding="utf-8"
    )
    update_env_file(env, {"TAILRD_LINK_DIR": r"C:\Users\Jane\Applications"})
    for bad in ("x\nGEMINI_API_KEY=evil", "$(rm -rf)", "a # b", "`id`"):
        with pytest.raises(ProfileValidationError):
            update_env_file(env, {"TAILRD_LINK_DIR": bad})
