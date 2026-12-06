from pathlib import Path

import pytest

from tailrd.errors import ProfileValidationError
from tailrd.models.application import Application
from tailrd.output.mirror import mirror_output, resolve_run_dir, sync_and_clean_output
from tailrd.settings_store import update_env_file
from tailrd.tracker.repo import TrackerRepo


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


def test_sync_and_clean_moves_output_rebases_tracker_and_keeps_demo(tmp_path: Path) -> None:
    out, run = build_output(tmp_path)
    # Demo folder must stay isolated in local output/demo and never pollute Windows destination.
    demo = out / "demo" / "Sample"
    demo.mkdir(parents=True)
    (demo / "CV.pdf").write_bytes(b"%PDF demo")

    db_path = tmp_path / "tailrd.db"
    repo = TrackerRepo(db_path)
    app = repo.add(
        Application(
            company="Acme Ltd", role="Engineer", job_id="J1", jd_hash="h1", run_dir=str(run)
        )
    )
    assert app.id is not None

    wsl_dest = tmp_path / "wsl_win"
    wsl_dest.mkdir()
    (wsl_dest / "existing.txt").write_text("keep me", encoding="utf-8")

    res = sync_and_clean_output(str(wsl_dest), out, db_path=db_path)
    assert res.warning is None
    assert res.active_dir == wsl_dest
    assert res.moved_files == 3
    # All non-demo files synced to Windows destination; existing Windows files untouched.
    assert (wsl_dest / "CV_Jane.pdf").read_bytes() == b"%PDF upload"
    assert (wsl_dest / "Acme-Ltd" / run.name / "CV.pdf").read_bytes() == b"%PDF cv"
    assert (wsl_dest / "existing.txt").read_text(encoding="utf-8") == "keep me"
    assert not (wsl_dest / "demo").exists()
    # Local output is cleaned (only demo remains).
    assert [p.name for p in out.iterdir()] == ["demo"]
    # Tracker run_dir was rebased to the Windows destination and resolves safely.
    updated = repo.get(app.id)
    assert updated is not None and updated.run_dir == str(wsl_dest / "Acme-Ltd" / run.name)
    assert (
        resolve_run_dir(out, str(wsl_dest), updated.run_dir)
        == (wsl_dest / "Acme-Ltd" / run.name).resolve()
    )


def test_sync_and_clean_unusable_destination_keeps_local_output_intact(tmp_path: Path) -> None:
    out, run = build_output(tmp_path)
    blocker = tmp_path / "file.txt"
    blocker.write_text("x", encoding="utf-8")
    res = sync_and_clean_output(str(blocker / "sub"), out)
    assert res.active_dir == out and res.warning and "Could not use" in res.warning
    assert (run / "CV.pdf").is_file()  # nothing deleted on failure
