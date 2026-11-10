"""Ollama adapter (local models; nothing leaves the machine)."""

from __future__ import annotations

from collections.abc import Callable
from urllib.parse import urlparse

import httpx

from tailrd.llm.base import BaseLlmClient, LlmRequest
from tailrd.llm.http import post_json
from tailrd.llm.retry import TransientLlmError

DEFAULT_BASE = "http://localhost:11434"
LOOPBACK = {"localhost", "127.0.0.1", "::1", "[::1]"}


def is_loopback(base_url: str) -> bool:
    """True if the server runs on this computer (an empty URL means the default local one)."""
    return (urlparse(base_url or DEFAULT_BASE).hostname or "").lower() in LOOPBACK


def list_models(base_url: str = "", http: httpx.Client | None = None) -> list[str]:
    """Names of the models installed in Ollama. Raises httpx.HTTPError when it is not running."""
    client = http or httpx.Client(timeout=3.0, trust_env=False)
    reply = client.get(f"{(base_url or DEFAULT_BASE).rstrip('/')}/api/tags")
    reply.raise_for_status()
    return sorted(str(m.get("name", "")) for m in reply.json().get("models", []) if m.get("name"))


class OllamaClient(BaseLlmClient):
    provider = "ollama"
    is_local = True

    def __init__(
        self,
        *,
        extract_model: str,
        write_model: str,
        base_url: str = "",
        http: httpx.Client | None = None,
        max_attempts: int = 4,
        sleep: Callable[[float], None] | None = None,
    ) -> None:
        super().__init__(
            extract_model=extract_model,
            write_model=write_model,
            max_attempts=max_attempts,
            sleep=sleep,
        )
        self._base = (base_url or DEFAULT_BASE).rstrip("/")
        self.is_local = is_loopback(base_url)  # a remote Ollama server is not "local"
        # Local models can be slow on the first call while they load. No proxy for a local server.
        self._http = http or httpx.Client(timeout=600.0, trust_env=not self.is_local)

    def _send(self, req: LlmRequest, model: str, json_mode: bool) -> str:
        body: dict[str, object] = {
            "model": model,
            "stream": False,
            "think": False,
            "messages": [
                {"role": "system", "content": req.system},
                {"role": "user", "content": req.user},
            ],
            "options": {"temperature": req.temperature, "num_ctx": 16384},
        }
        if req.max_output_tokens:
            body["options"] = {**body["options"], "num_predict": req.max_output_tokens}  # type: ignore[dict-item]
        if json_mode:
            body["format"] = "json"
        data = post_json(
            self._http, f"{self._base}/api/chat", headers={}, body=body, provider="Ollama"
        )
        content = (data.get("message") or {}).get("content")
        if not content:
            raise TransientLlmError("Ollama returned an empty answer")
        return str(content)
