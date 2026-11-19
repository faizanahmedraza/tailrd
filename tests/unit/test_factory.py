from tailrd.config import Settings
from tailrd.llm.factory import create_client
from tailrd.llm.ollama import OllamaClient


def make(provider: str) -> Settings:
    return Settings(_env_file=None, TAILRD_LLM_PROVIDER=provider, GEMINI_API_KEY="k")  # type: ignore[call-arg]


def test_factory_builds_each_provider() -> None:
    assert create_client(make("gemini")).provider == "gemini"
    assert create_client(make("ollama")).is_local
    assert create_client(make("fake")).provider == "fake"


def test_factory_passes_timeout_and_num_ctx_to_ollama() -> None:
    s = Settings(
        _env_file=None,
        TAILRD_LLM_PROVIDER="ollama",
        TAILRD_LLM_TIMEOUT_S=300.0,
        TAILRD_OLLAMA_NUM_CTX=4096,
    )
    client = create_client(s)
    assert isinstance(client, OllamaClient)
    assert client._http.timeout.read == 300.0
    assert client._http.timeout.connect == 1.5
    assert client._num_ctx == 4096
