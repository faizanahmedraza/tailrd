import time
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from tailrd import ai_status as ai_module
from tailrd.ai_status import ai_status
from tailrd.api.main import create_app
from tailrd.config import Settings
from tailrd.llm.base import LlmRequest
from tailrd.llm.fake import FakeLlmClient
from tailrd.profile.parser import parse_profile
from tailrd.profile.rules import parse_with_rules


def settings(tmp_path: Path, provider: str = "ollama", **env: str) -> Settings:
    return Settings(  # type: ignore[call-arg]
        _env_file=None, TAILRD_LLM_PROVIDER=provider, TAILRD_DATA_DIR=str(tmp_path / "data"), **env
    )


def test_status_ollama_not_installed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ai_module, "is_ollama_reachable", lambda _u: False)
    monkeypatch.setattr(ai_module.shutil, "which", lambda _n: None)
    s = ai_status(settings(tmp_path))
    assert not s.ready and "not installed" in s.headline and "built-in reader" in s.detail


def test_status_ollama_installed_but_stopped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(ai_module, "is_ollama_reachable", lambda _u: False)
    monkeypatch.setattr(ai_module.shutil, "which", lambda _n: "ollama.exe")
    s = ai_status(settings(tmp_path))
    assert not s.ready and "not running" in s.headline


def test_status_ollama_missing_model_and_ready(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(ai_module, "is_ollama_reachable", lambda _u: True)
    monkeypatch.setattr(ai_module, "list_models", lambda _u: ["llama3.2:latest"])
    s = ai_status(settings(tmp_path))
    assert not s.ready and "ollama pull qwen3:14b" in s.detail
    monkeypatch.setattr(ai_module, "list_models", lambda _u: ["qwen3:14b"])
    assert ai_status(settings(tmp_path)).ready


def test_status_remote_provider_needs_a_key(tmp_path: Path) -> None:
    missing = ai_status(settings(tmp_path, "gemini"))
    assert not missing.ready and "No API key for gemini" in missing.headline
    ready = ai_status(settings(tmp_path, "gemini", GEMINI_API_KEY="k"))
    assert ready.ready and not ready.local and "sent to gemini" in ready.detail


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.setattr(ai_module, "is_ollama_reachable", lambda _u: False)
    monkeypatch.setattr(ai_module.shutil, "which", lambda _n: None)
    with TestClient(create_app(settings(tmp_path)), follow_redirects=True) as c:
        c.headers["x-tailrd-token"] = c.app.state.token  # type: ignore[attr-defined]
        yield c


def test_import_form_has_a_generic_button_and_explains_the_missing_model(
    client: TestClient,
) -> None:
    page = client.get("/profile").text
    assert "Build my profile" in page and "Read my CV" not in page
    assert "Prefer to build item by item" not in page
    assert "Ollama is not installed on this computer." in page
    assert 'name="use_ai" value="1" disabled' in page  # cannot be ticked while unusable
    assert "Your CV file" in page and "Add more details" in page
    assert "No CV? Describe yourself instead" in page


def test_settings_explains_what_ollama_is_and_how_to_install_it(client: TestClient) -> None:
    page = client.get("/settings").text
    assert "What is Ollama and how do I install it?" in page
    assert "ollama.com/download" in page and "ollama pull qwen3:14b" in page


def test_messages_are_marked_for_the_toast_tray(client: TestClient) -> None:
    page = client.get("/profile").text
    assert 'id="toast-tray"' in page
    bad = client.post("/profile/import", data={})
    assert bad.status_code == 400 and 'data-toast="error"' in bad.text
    # The pop-up fades, so the error page also keeps the reason under its heading.
    assert "data-error-message" in bad.text
    client.post("/profile/delete", data={"path": "experience.0"})
    assert client.get("/tracker/compare", params={"a": 1, "b": 2}).status_code == 400


def test_a_slow_model_cannot_block_the_import() -> None:
    def slow(_req: LlmRequest) -> str:
        time.sleep(2)
        return "{}"

    start = time.time()
    result = parse_profile("Sam Doe\nPython developer\n" * 3, FakeLlmClient(slow), time_limit=0.2)
    assert time.time() - start < 1.5
    assert result.source == "rules" and "did not answer within 0 seconds" in result.warnings[0]


def test_free_text_does_not_become_the_name() -> None:
    p = parse_with_rules(
        "Sam Doe, sam@example.com. Python developer at Acme Ltd, London from 2020 to 2024."
    )
    assert p.contact.full_name == "Sam Doe" and p.contact.email == "sam@example.com"
    none = parse_with_rules(
        "I am a python developer with five years of experience in London and Leeds."
    )
    assert none.contact.full_name == ""
    assert parse_with_rules("Lena Schneider\nlena@example.de").contact.full_name == "Lena Schneider"
