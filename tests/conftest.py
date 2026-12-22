import os
import socket
from typing import Any

import pytest

_PREFIXES = ("TAILRD_", "GEMINI_", "GOOGLE_API", "OPENAI_", "ANTHROPIC_")


@pytest.fixture(autouse=True)
def clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    # Keep the developer's real keys and settings out of tests.
    for name in list(os.environ):
        if name.startswith(_PREFIXES):
            monkeypatch.delenv(name)
    # The repo's own `.env` (link folder, keys) must not reach tests either; a test that needs
    # one passes `_env_file=` explicitly, which still wins over this default.
    from tailrd.config import Settings, get_settings

    monkeypatch.setitem(Settings.model_config, "env_file", None)
    get_settings.cache_clear()


@pytest.fixture(autouse=True)
def no_ollama(monkeypatch: pytest.MonkeyPatch) -> None:
    """Tests behave the same whether or not the developer runs Ollama. Refusing at once also
    saves the 2 s Windows takes to refuse a closed local port."""
    connect = socket.create_connection

    def refuse_ollama(address: tuple[str, int], *args: Any, **kwargs: Any) -> socket.socket:
        if address[1] == 11434:
            raise ConnectionRefusedError("no Ollama in tests")
        return connect(address, *args, **kwargs)

    monkeypatch.setattr(socket, "create_connection", refuse_ollama)


@pytest.fixture
def no_network(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Fail the test on any connection or DNS lookup that is not loopback.

    The value is the list of blocked attempts (also those a library swallowed)."""
    from privacy_guard import block_network

    return block_network(monkeypatch)
