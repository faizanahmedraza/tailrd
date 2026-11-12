from pathlib import Path

import pytest

from tailrd.errors import ProfileValidationError
from tailrd.output.mirror import mirror_output
from tailrd.settings_store import update_env_file


def build_output(tmp_path: Path) -> tuple[Path, Path]:
    out = tmp_path / "out"
    run = out / "Acme-Ltd" / "J1_20261107-140509"
    run.mkdir(parents=True)
    (run / "CV.pdf").write_bytes(b"%PDF cv")
    (run / "analysis.md").write_text("report", encoding="utf-8")
    (out / "CV_Jane.pdf").write_bytes(b"%PDF upload")
    return out, run


def test_empty_setting_means_no_copy(tmp_path: Path) -> None:
    out, run = build_output(tmp_path)
    res = mirror_output("  ", out, run)
    assert res.folder is None and res.warning is None


def test_the_whole_output_folder_is_copied_as_real_files(tmp_path: Path) -> None:
    out, run = build_output(tmp_path)
    res = mirror_output(str(tmp_path / "copy"), out, run)
    assert res.warning is None and res.folder == tmp_path / "copy" / "Acme-Ltd" / run.name
    assert (tmp_path / "copy" / "CV_Jane.pdf").read_bytes() == b"%PDF upload"
    assert (res.folder / "CV.pdf").read_bytes() == b"%PDF cv"
    assert not any(p.is_symlink() for p in (tmp_path / "copy").rglob("*"))


def test_a_rerun_updates_changed_files_and_keeps_everything_else(tmp_path: Path) -> None:
    out, run = build_output(tmp_path)
    mirror_output(str(tmp_path / "copy"), out, run)
    (tmp_path / "copy" / "extra.txt").write_text("mine", encoding="utf-8")
    (out / "CV_Jane.pdf").write_bytes(b"%PDF upload, newer and longer")
    mirror_output(str(tmp_path / "copy"), out, run)
    assert (tmp_path / "copy" / "CV_Jane.pdf").read_bytes() == b"%PDF upload, newer and longer"
    assert (tmp_path / "copy" / "extra.txt").read_text(encoding="utf-8") == "mine"


def test_the_copy_folder_cannot_be_the_output_folder_or_inside_it(tmp_path: Path) -> None:
    out, run = build_output(tmp_path)
    for bad in (out, out / "inside"):
        res = mirror_output(str(bad), out, run)
        assert res.folder is None and res.warning and "must not be" in res.warning


def test_unusable_folder_gives_a_warning_not_an_error(tmp_path: Path) -> None:
    out, run = build_output(tmp_path)
    blocker = tmp_path / "file.txt"
    blocker.write_text("x", encoding="utf-8")
    res = mirror_output(str(blocker / "sub"), out, run)
    assert res.folder is None and res.warning and "Could not copy" in res.warning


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
