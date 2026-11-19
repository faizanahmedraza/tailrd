from pathlib import Path

import pytest

from tailrd.config import Settings
from tailrd.errors import ConfigError


def make(**env: str) -> Settings:
    return Settings(_env_file=None, **env)  # type: ignore[call-arg]


def test_defaults_do_not_need_a_key() -> None:
    s = make()
    assert s.llm_provider == "ollama"
    assert s.is_local_provider
    assert s.write_model and s.extract_model


def test_missing_key_raises_only_when_requested() -> None:
    s = make(TAILRD_LLM_PROVIDER="gemini")
    with pytest.raises(ConfigError, match="GEMINI_API_KEY"):
        s.api_key()


def test_auto_selects_provider_when_creds_present() -> None:
    s_anth = make(ANTHROPIC_API_KEY="sk-ant-123")
    assert s_anth.llm_provider == "anthropic"
    assert s_anth.write_model == "claude-sonnet-5-5"
    s_oai = make(OPENAI_API_KEY="sk-proj-123")
    assert s_oai.llm_provider == "openai"
    assert s_oai.write_model == "gpt-4.1"


def test_env_override(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TAILRD_LLM_PROVIDER", "ollama")
    monkeypatch.setenv("TAILRD_DATA_DIR", "somewhere")
    monkeypatch.setenv("TAILRD_LLM_WRITE_MODEL", "my-model")
    s = make()
    assert s.llm_provider == "ollama"
    assert s.is_local_provider
    assert s.write_model == "my-model"
    assert s.profile_dir == Path("somewhere") / "profile"
    assert s.api_key() == ""


def test_key_is_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "abc123")
    s = make()
    assert s.api_key() == "abc123"
    assert "abc123" not in repr(s)
