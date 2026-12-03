import os

import pytest

_PREFIXES = ("TAILRD_", "GEMINI_", "GOOGLE_API", "OPENAI_", "ANTHROPIC_")


@pytest.fixture(autouse=True)
def clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    # Keep the developer's real keys and settings out of tests.
    for name in list(os.environ):
        if name.startswith(_PREFIXES):
            monkeypatch.delenv(name)


@pytest.fixture
def no_network(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Fail the test on any connection or DNS lookup that is not loopback.

    The value is the list of blocked attempts (also those a library swallowed)."""
    from privacy_guard import block_network

    return block_network(monkeypatch)
