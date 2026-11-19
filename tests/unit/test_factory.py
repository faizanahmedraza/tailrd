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
        TAILRD_LLM_TIMEOUT_S=240.0,
        TAILRD_OLLAMA_NUM_CTX=4096,
    )
    client = create_client(s)
    assert isinstance(client, OllamaClient)
    assert client._http.timeout.read == 240.0
    assert client._http.timeout.connect == 1.5
    assert client._num_ctx == 4096


def test_default_timeout_is_300_for_ollama_and_120_for_remote() -> None:
    ollama = Settings(_env_file=None, TAILRD_LLM_PROVIDER="ollama")
    ollama_empty = Settings(_env_file=None, TAILRD_LLM_PROVIDER="ollama", TAILRD_LLM_TIMEOUT_S="")
    gemini = Settings(_env_file=None, TAILRD_LLM_PROVIDER="gemini", GEMINI_API_KEY="k")
    assert ollama.effective_llm_timeout_s == 300.0
    assert ollama_empty.effective_llm_timeout_s == 300.0
    assert gemini.effective_llm_timeout_s == 120.0
    ollama_client = create_client(ollama)
    assert isinstance(ollama_client, OllamaClient)
    assert ollama_client._http.timeout.read == 300.0
