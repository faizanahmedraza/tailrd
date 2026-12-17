"""Backup on one computer, restore on another: synthetic data in temporary folders only."""

import io
import json
import sqlite3
import zipfile
from contextlib import closing
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from tailrd.api.main import create_app
from tailrd.backup import MANIFEST, create_backup, restore_backup
from tailrd.cli import app as cli
from tailrd.config import Settings, get_settings
from tailrd.errors import TailrdError
from tailrd.models.application import Application
from tailrd.tracker.repo import TrackerRepo


def _settings(root: Path, **extra: str) -> Settings:
    return Settings(  # type: ignore[call-arg]
        _env_file=None,
        TAILRD_DATA_DIR=str(root / "data"),
        TAILRD_OUTPUT_DIR=str(root / "output"),
        **extra,  # type: ignore[arg-type]
    )


def _repo(settings: Settings) -> TrackerRepo:
    return TrackerRepo(settings.data_dir / "tailrd.db")


def _fill(settings: Settings, company: str) -> Path:
    """One application with a job folder, plus a photo and things that must stay out."""
    folder = settings.output_dir / company / "Engineer"
    folder.mkdir(parents=True)
    (folder / "answers.json").write_text(f"answer for {company}", encoding="utf-8")
    app = _repo(settings).add(
        Application(
            company=company, role="Engineer", job_id="", jd_hash=company, run_dir=str(folder)
        )
    )
    _repo(settings).update(app.id or 0, status="applied")
    photo = settings.data_dir / "profile" / "assets" / "photo.jpg"
    photo.parent.mkdir(parents=True, exist_ok=True)
    photo.write_bytes(company.encode())
    (settings.data_dir / "profile" / "index.db").write_bytes(b"search index")
    (settings.data_dir / ".ui_token").write_text("session-token", encoding="utf-8")
    return folder


def _backup(settings: Settings) -> io.BytesIO:
    file = io.BytesIO()
    create_backup(settings, file)
    file.seek(0)
    return file


def _zip(files: dict[str, str]) -> io.BytesIO:
    file = io.BytesIO()
    with zipfile.ZipFile(file, "w") as archive:
        for name, text in files.items():
            archive.writestr(name, text)
    file.seek(0)
    return file


def test_restore_on_another_computer(tmp_path: Path) -> None:
    old = _settings(
        tmp_path / "old",
        TAILRD_LLM_PROVIDER="gemini",
        GEMINI_API_KEY="super-secret-key",
        TAILRD_GMAIL_APP_PASSWORD="app-password",
        TAILRD_GMAIL_ADDRESS="alex@example.com",
        TAILRD_JOB_SEARCH_ENABLED="true",
    )
    _fill(old, "Acme")
    file = _backup(old)
    with zipfile.ZipFile(file) as archive:
        assert set(archive.namelist()) == {
            MANIFEST,
            "data/tailrd.db",
            "data/profile/assets/photo.jpg",
            "output/Acme/Engineer/answers.json",
        }
        everything = b"".join(archive.read(n) for n in archive.namelist())
    assert b"super-secret-key" not in everything and b"app-password" not in everything

    new = _settings(tmp_path / "new", OPENAI_API_KEY="other-key")
    env = tmp_path / "new" / ".env"
    result = restore_backup(new, file, env)

    assert (result.applications, result.files, result.previous) == (1, 1, None)
    (app,) = _repo(new).list_all()
    assert app.status == "applied"
    assert [s.status for s in _repo(new).histories()[app.id or 0]] == ["applied"]
    folder = new.output_dir.resolve() / "Acme" / "Engineer"
    assert Path(app.run_dir) == folder
    assert (folder / "answers.json").read_text(encoding="utf-8") == "answer for Acme"
    assert (new.data_dir / "profile" / "assets" / "photo.jpg").read_bytes() == b"Acme"
    assert (new.llm_provider, new.gmail_address, new.job_search_enabled) == (
        "gemini",
        "alex@example.com",
        True,
    )
    assert new.openai_api_key.get_secret_value() == "other-key"
    assert "TAILRD_LLM_PROVIDER=gemini" in env.read_text(encoding="utf-8")


def test_restore_replaces_data_and_can_be_undone(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    env = tmp_path / ".env"
    _fill(settings, "Acme")
    first = _backup(settings)
    later = _fill(settings, "Globex")

    result = restore_backup(settings, first, env)
    assert [a.company for a in _repo(settings).list_all()] == ["Acme"]
    assert (later / "answers.json").is_file()  # job folders are never deleted
    assert not list(settings.data_dir.glob(".restore-*"))

    assert result.previous is not None
    with result.previous.open("rb") as fh:
        restore_backup(settings, fh, env)
    assert {a.company for a in _repo(settings).list_all()} == {"Acme", "Globex"}


def test_damaged_tracker_does_not_block_the_restore(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    _fill(settings, "Acme")
    good = _backup(settings)
    (settings.data_dir / "tailrd.db").write_bytes(b"not a database " * 100)
    with pytest.raises(TailrdError, match="cannot be read"):
        create_backup(settings, io.BytesIO())
    restore_backup(settings, good, tmp_path / ".env")
    assert [a.company for a in _repo(settings).list_all()] == ["Acme"]


def _manifest(**changes: object) -> str:
    return json.dumps({"format": 1, "created_at": "2026-12-17", "settings": {}} | changes)


@pytest.mark.parametrize(
    "file",
    [
        io.BytesIO(b"no zip at all"),
        _zip({"readme.txt": "some other zip"}),
        _zip({MANIFEST: "[]"}),
        _zip({MANIFEST: _manifest(format=99)}),
        _zip({MANIFEST: _manifest(), "output/../../evil.txt": "x"}),
        _zip({MANIFEST: _manifest(), "output/C:/evil.txt": "x"}),
        _zip({MANIFEST: _manifest(), "data/.ui_token": "x"}),
        _zip({MANIFEST: _manifest(), "data": "x"}),
        _zip({MANIFEST: _manifest(), "data/tailrd.db": "not a database " * 100}),
    ],
)
def test_bad_files_change_nothing(tmp_path: Path, file: io.BytesIO) -> None:
    settings = _settings(tmp_path)
    _fill(settings, "Acme")
    before = {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()}
    with pytest.raises(TailrdError):
        restore_backup(settings, file, tmp_path / ".env")
    assert {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()} == before


def test_a_file_in_use_puts_everything_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = _settings(tmp_path)
    _fill(settings, "Acme")
    file = _backup(settings)
    _fill(settings, "Globex")
    real = Path.replace

    def replace(self: Path, target: Path) -> Path:
        if self.name == "profile" and self.parent.name == "new":
            raise PermissionError("in use")
        return real(self, target)

    monkeypatch.setattr(Path, "replace", replace)
    with pytest.raises(TailrdError, match="unchanged"):
        restore_backup(settings, file, tmp_path / ".env")
    assert {a.company for a in _repo(settings).list_all()} == {"Acme", "Globex"}
    assert (settings.data_dir / "profile" / "assets" / "photo.jpg").read_bytes() == b"Globex"


def test_unusable_setting_is_reported_not_written(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    saved = {
        "TAILRD_LLM_WRITE_MODEL": "x\nGEMINI_API_KEY=evil",
        "TAILRD_MAIL_SCAN_DAYS": "9999",
        "TAILRD_LLM_BASE_URL": "http://elsewhere.example",
        "TAILRD_CV_MODE": "strict",
    }
    env = tmp_path / ".env"
    result = restore_backup(settings, _zip({MANIFEST: _manifest(settings=saved)}), env)
    assert result.skipped_settings == ["TAILRD_LLM_WRITE_MODEL", "TAILRD_MAIL_SCAN_DAYS"]
    assert env.read_text(encoding="utf-8") == "TAILRD_CV_MODE=strict\n"
    assert settings.cv_mode == "strict" and settings.llm_base_url == ""


def test_settings_page_downloads_and_restores(tmp_path: Path) -> None:
    settings = _settings(tmp_path, TAILRD_LLM_PROVIDER="fake")
    app = create_app(settings)
    app.state.env_path = tmp_path / ".env"
    with TestClient(app, follow_redirects=True) as client:
        client.headers["x-tailrd-token"] = app.state.token
        assert "/settings/backup" in client.get("/settings").text
        _fill(settings, "Acme")
        download = client.get("/settings/backup")
        assert download.headers["content-type"] == "application/zip"
        assert "tailrd-backup-" in download.headers["content-disposition"]
        with closing(sqlite3.connect(settings.data_dir / "tailrd.db")) as conn, conn:
            conn.execute("DELETE FROM applications")
        upload = {"file": ("backup.zip", download.content, "application/zip")}
        refused = client.post("/settings/restore", files=upload)
        assert refused.status_code == 400 and not _repo(settings).list_all()
        page = client.post("/settings/restore", files=upload, data={"confirm": "1"})
        assert "1 application and 1 file in job folders" in page.text
    assert [a.company for a in _repo(settings).list_all()] == ["Acme"]


def test_command_line(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)  # the restore writes .env in the current folder
    monkeypatch.setenv("TAILRD_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("TAILRD_OUTPUT_DIR", str(tmp_path / "output"))
    get_settings.cache_clear()
    try:
        settings = get_settings()
        _fill(settings, "Acme")
        usb = tmp_path / "usb"
        usb.mkdir()
        run = CliRunner().invoke
        assert run(cli, ["backup", str(usb)], input="n\n").exit_code == 1
        assert not list(usb.iterdir())
        assert run(cli, ["backup", str(usb)], input="y\n").exit_code == 0
        (file,) = usb.iterdir()
        content = file.read_bytes()
        assert run(cli, ["backup", str(file)], input="y\n").exit_code == 1  # never replaces a file
        assert file.read_bytes() == content
        for bad in (settings.data_dir, settings.output_dir / "b.zip", tmp_path / "none" / "b.zip"):
            assert run(cli, ["backup", str(bad)], input="y\n").exit_code == 1

        _fill(settings, "Globex")
        assert run(cli, ["restore", str(file)], input="n\n").exit_code == 1
        assert len(_repo(settings).list_all()) == 2
        done = run(cli, ["restore", str(file)], input="y\n")
        assert done.exit_code == 0 and "before-restore-" in done.output
        assert [a.company for a in _repo(settings).list_all()] == ["Acme"]
    finally:
        get_settings.cache_clear()
