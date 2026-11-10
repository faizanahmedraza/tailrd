from tailrd.config import Settings
from tailrd.llm.factory import create_client


def make(provider: str) -> Settings:
    return Settings(_env_file=None, TAILRD_LLM_PROVIDER=provider, GEMINI_API_KEY="k")  # type: ignore[call-arg]


def test_factory_builds_each_provider() -> None:
    assert create_client(make("gemini")).provider == "gemini"
    assert create_client(make("ollama")).is_local
    assert create_client(make("fake")).provider == "fake"
