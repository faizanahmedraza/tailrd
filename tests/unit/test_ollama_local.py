import httpx
import pytest

from tailrd.config import Settings
from tailrd.doctor import _check_ollama
from tailrd.llm.ollama import OllamaClient, is_loopback, list_models


def test_loopback_detection() -> None:
    assert (
        is_loopback("")
        and is_loopback("http://localhost:11434")
        and is_loopback("http://127.0.0.1:1")
    )
    assert is_loopback("http://[::1]:11434")
    assert not is_loopback("http://gpu-box.local:11434") and not is_loopback(
        "https://ollama.example.com"
    )


def test_a_remote_ollama_server_is_not_called_local() -> None:
    remote = OllamaClient(extract_model="m", write_model="m", base_url="http://gpu-box.local:11434")
    assert not remote.is_local and OllamaClient(extract_model="m", write_model="m").is_local
    on = Settings(_env_file=None, TAILRD_LLM_PROVIDER="ollama")  # type: ignore[call-arg]
    assert on.is_local_provider
    far = Settings(
        _env_file=None,
        TAILRD_LLM_PROVIDER="ollama",
        TAILRD_LLM_BASE_URL="http://gpu-box.local:11434",
    )  # type: ignore[call-arg]
    assert not far.is_local_provider
    assert not Settings(_env_file=None, TAILRD_LLM_PROVIDER="gemini").is_local_provider  # type: ignore[call-arg]


def _client(models: list[str]) -> httpx.Client:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/tags"
        return httpx.Response(200, json={"models": [{"name": m} for m in models]})

    return httpx.Client(transport=httpx.MockTransport(handler))


def test_list_models_sorted() -> None:
    assert list_models(http=_client(["qwen3:14b", "llama3.2:latest"])) == [
        "llama3.2:latest",
        "qwen3:14b",
    ]


def test_doctor_reports_missing_model_and_unreachable_server(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    s = Settings(_env_file=None, TAILRD_LLM_PROVIDER="ollama")  # type: ignore[call-arg]
    monkeypatch.setattr("tailrd.doctor.list_models", lambda _base: ["qwen3:14b"])
    ok = _check_ollama(s, "local")
    assert ok.ok and "qwen3:14b" in ok.message

    monkeypatch.setattr("tailrd.doctor.list_models", lambda _base: ["llama3.2:latest"])
    bad = _check_ollama(s, "local")
    assert not bad.ok and "ollama pull qwen3:14b" in bad.message

    def down(_base: str) -> list[str]:
        raise httpx.ConnectError("refused")

    monkeypatch.setattr("tailrd.doctor.list_models", down)
    gone = _check_ollama(s, "local")
    assert not gone.ok and "not reachable" in gone.message
