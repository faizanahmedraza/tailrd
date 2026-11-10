import os

import pytest

_PREFIXES = ("TAILRD_", "GEMINI_", "GOOGLE_API", "OPENAI_", "ANTHROPIC_")


@pytest.fixture(autouse=True)
def clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    # Keep the developer's real keys and settings out of tests.
    for name in list(os.environ):
        if name.startswith(_PREFIXES):
            monkeypatch.delenv(name)
