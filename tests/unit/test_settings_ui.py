from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from tailrd.api.main import create_app
from tailrd.config import Settings
from tailrd.errors import ProfileValidationError
from tailrd.settings_store import update_env_file


def test_update_keeps_other_lines_and_comments(tmp_path: Path) -> None:
    env = tmp_path / ".env"
    env.write_text(
        "# my settings\nGEMINI_API_KEY=secret\nTAILRD_LLM_PROVIDER=gemini\nTAILRD_HTTP_PROXY=http://p:1\n",
        encoding="utf-8",
    )
    update_env_file(env, {"TAILRD_LLM_PROVIDER": "ollama", "TAILRD_LLM_WRITE_MODEL": "qwen3:14b"})
    assert env.read_text(encoding="utf-8").splitlines() == [
        "# my settings",
        "GEMINI_API_KEY=secret",
        "TAILRD_LLM_PROVIDER=ollama",
        "TAILRD_HTTP_PROXY=http://p:1",
        "TAILRD_LLM_WRITE_MODEL=qwen3:14b",
    ]


def test_update_creates_file_and_rejects_unsafe_values(tmp_path: Path) -> None:
    env = tmp_path / "new" / ".env"
    update_env_file(env, {"TAILRD_LLM_PROVIDER": "fake"})
    assert env.read_text(encoding="utf-8") == "TAILRD_LLM_PROVIDER=fake\n"
    for bad in ("a b", "x\nGEMINI_API_KEY=evil", "$(rm)", "x" * 101):
        with pytest.raises(ProfileValidationError):
            update_env_file(env, {"TAILRD_LLM_WRITE_MODEL": bad})
    with pytest.raises(ProfileValidationError):
        update_env_file(env, {"bad key": "x"})


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    settings = Settings(  # type: ignore[call-arg]
        _env_file=None,
        TAILRD_LLM_PROVIDER="gemini",
        GEMINI_API_KEY="super-secret-key",
        TAILRD_DATA_DIR=str(tmp_path / "data"),
    )
    app = create_app(settings)
    app.state.env_path = tmp_path / ".env"
    with TestClient(app, follow_redirects=True) as c:
        c.headers["x-tailrd-token"] = app.state.token
        yield c


def test_page_shows_key_status_never_the_key(client: TestClient) -> None:
    page = client.get("/settings").text
    assert "super-secret-key" not in page and "<strong>set</strong>" in page
    assert "gemini-3.5-flash" in page


def test_save_writes_env_and_confirms(client: TestClient, tmp_path: Path) -> None:
    done = client.post(
        "/settings",
        data={"provider": "ollama", "write_model": "qwen3:14b", "extract_model": ""},
    )
    assert "Restart Tailrd" in done.text
    text = (tmp_path / ".env").read_text(encoding="utf-8")
    assert "TAILRD_LLM_PROVIDER=ollama" in text and "TAILRD_LLM_WRITE_MODEL=qwen3:14b" in text
    assert "super-secret-key" not in text
    assert client.post("/settings", data={"provider": "skynet"}).status_code == 400
    bad = client.post("/settings", data={"provider": "gemini", "write_model": "a b"})
    assert bad.status_code == 400 and "letters, digits" in bad.text


def test_extra_documents_folder_can_be_a_windows_path(client: TestClient, tmp_path: Path) -> None:
    folder = r"C:\Users\Jane Doe\Documents\Certificates"
    data = {"provider": "ollama", "extra_docs_dir": folder}
    assert client.post("/settings", data=data).status_code == 200
    env = tmp_path / ".env"
    assert f"TAILRD_EXTRA_DOCS_DIR={folder}" in env.read_text(encoding="utf-8")
    assert Settings(_env_file=env).extra_docs_dir == folder  # type: ignore[call-arg]
    bad = client.post("/settings", data={**data, "extra_docs_dir": "a # b"})
    assert bad.status_code == 400 and "folder path" in bad.text


def test_adding_api_key_auto_selects_provider(client: TestClient, tmp_path: Path) -> None:
    done = client.post(
        "/settings",
        data={
            "provider": "ollama",
            "write_model": "",
            "extract_model": "",
            "anthropic_api_key": "sk-ant-api03-testkey123",
        },
    )
    assert done.status_code == 200
    text = (tmp_path / ".env").read_text(encoding="utf-8")
    assert "ANTHROPIC_API_KEY=sk-ant-api03-testkey123" in text
    assert "TAILRD_LLM_PROVIDER=anthropic" in text
    assert "sk-ant-api03-testkey123" not in done.text


def test_saving_font_line_spacing_and_preferred_layout(client: TestClient, tmp_path: Path) -> None:
    done = client.post(
        "/settings",
        data={
            "provider": "ollama",
            "doc_font": "Liberation Serif",
            "doc_line_spacing": "1.4",
            "default_layout": "modern_two_column",
        },
    )
    assert done.status_code == 200
    text = (tmp_path / ".env").read_text(encoding="utf-8")
    assert "TAILRD_DOC_FONT=Liberation Serif" in text
    assert "TAILRD_DOC_LINE_SPACING=1.4" in text
    assert "TAILRD_DEFAULT_LAYOUT=modern_two_column" in text


def test_link_folder_is_saved_and_shown(client: TestClient, tmp_path: Path) -> None:
    assert 'name="link_dir"' in client.get("/settings").text
    done = client.post(
        "/settings", data={"provider": "ollama", "link_dir": "/mnt/c/Users/Jane Doe/Applications"}
    )
    assert done.status_code == 200
    assert "TAILRD_LINK_DIR=/mnt/c/Users/Jane Doe/Applications" in (tmp_path / ".env").read_text(
        encoding="utf-8"
    )
    assert 'value="/mnt/c/Users/Jane Doe/Applications"' in client.get("/settings").text
    assert (
        client.post("/settings", data={"provider": "ollama", "link_dir": "a$b"}).status_code == 400
    )


def test_setting_clearing_and_reentering_link_dir_syncs_and_cleans_output(
    client: TestClient, tmp_path: Path
) -> None:
    settings = client.app.state.settings  # type: ignore[attr-defined]
    local_out = tmp_path / "local_out"
    settings.output_dir = local_out
    wsl_dest = tmp_path / "win_apps"

    # 1. Existing file in local output/ is synced when link_dir is set, and local output/ is cleaned.
    (local_out / "CoA").mkdir(parents=True)
    (local_out / "CoA" / "CV.pdf").write_bytes(b"%PDF a")
    r1 = client.post("/settings", data={"provider": "ollama", "link_dir": str(wsl_dest)})
    assert r1.status_code == 200 and "Synced 1 file" in r1.text
    assert (wsl_dest / "CoA" / "CV.pdf").read_bytes() == b"%PDF a"
    assert not any(local_out.iterdir())

    # 2. Removing link_dir switches back to local output/.
    r2 = client.post("/settings", data={"provider": "ollama", "link_dir": ""})
    assert r2.status_code == 200
    assert settings.effective_output_dir == local_out
    (local_out / "CoB").mkdir(parents=True)
    (local_out / "CoB" / "CV.pdf").write_bytes(b"%PDF b")

    # 3. Re-entering link_dir syncs CoB over, keeps CoA, and cleans local output/ again.
    r3 = client.post("/settings", data={"provider": "ollama", "link_dir": str(wsl_dest)})
    assert r3.status_code == 200 and "Synced 1 file" in r3.text
    assert (wsl_dest / "CoA" / "CV.pdf").read_bytes() == b"%PDF a"
    assert (wsl_dest / "CoB" / "CV.pdf").read_bytes() == b"%PDF b"
    assert not any(local_out.iterdir())


def test_cv_content_mode_is_a_setting(client: TestClient, tmp_path: Path) -> None:
    assert 'name="cv_mode" value="tailored" checked' in client.get("/settings").text
    done = client.post("/settings", data={"provider": "ollama", "cv_mode": "strict"})
    assert done.status_code == 200
    assert "TAILRD_CV_MODE=strict" in (tmp_path / ".env").read_text(encoding="utf-8")
    assert 'name="cv_mode" value="strict" checked' in client.get("/settings").text
    client.post("/settings", data={"provider": "ollama", "cv_mode": "nonsense"})
    assert "TAILRD_CV_MODE=tailored" in (tmp_path / ".env").read_text(encoding="utf-8")
