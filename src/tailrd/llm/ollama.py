"""Ollama adapter (local models; nothing leaves the machine)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any
from urllib.parse import urlparse

import httpx

from tailrd.llm.base import BaseLlmClient, LlmRequest
from tailrd.llm.http import post_json
from tailrd.llm.retry import TransientLlmError

# Not "localhost": Windows tries IPv6 first and waits, and Ollama listens on IPv4.
DEFAULT_BASE = "http://127.0.0.1:11434"
LOOPBACK = {"localhost", "127.0.0.1", "::1", "[::1]"}


def is_loopback(base_url: str) -> bool:
    """True if the server runs on this computer (an empty URL means the default local one)."""
    return (urlparse(base_url or DEFAULT_BASE).hostname or "").lower() in LOOPBACK


def is_ollama_reachable(base_url: str = "") -> bool:
    """Fast check (<0.3s) whether a local/remote Ollama server is listening."""
    try:
        client = httpx.Client(timeout=0.3, trust_env=False)
        reply = client.get(f"{(base_url or DEFAULT_BASE).rstrip('/')}/api/tags")
        return reply.status_code == 200
    except httpx.HTTPError:
        return False


def list_models(base_url: str = "", http: httpx.Client | None = None) -> list[str]:
    """Names of the models installed in Ollama. Raises httpx.HTTPError when it is not running."""
    # Windows needs 2 s to refuse a closed local port, and pages ask this while they load.
    connect = 0.3 if is_loopback(base_url) else 1.5
    client = http or httpx.Client(timeout=httpx.Timeout(1.5, connect=connect), trust_env=False)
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
        timeout_s: float = 300.0,
        num_ctx: int = 8192,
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
        self._num_ctx = num_ctx
        self.is_local = is_loopback(base_url)  # a remote Ollama server is not "local"
        # Fast connect timeout (1.5s) so an unreachable server fails immediately instead of hanging.
        self._http = http or httpx.Client(
            timeout=httpx.Timeout(timeout_s, connect=1.5), trust_env=not self.is_local
        )

    def _send_structured(self, req: LlmRequest, model: str, json_schema: dict[str, Any]) -> str:
        return self._send(req, model, json_mode=True, json_schema=json_schema)

    def _send(
        self,
        req: LlmRequest,
        model: str,
        json_mode: bool,
        json_schema: dict[str, Any] | None = None,
    ) -> str:
        body: dict[str, object] = {
            "model": model,
            "stream": False,
            "think": False,
            "messages": [
                {"role": "system", "content": req.system},
                {"role": "user", "content": req.user},
            ],
            "options": {"temperature": req.temperature, "num_ctx": self._num_ctx},
        }
        if req.max_output_tokens:
            body["options"] = {**body["options"], "num_predict": req.max_output_tokens}  # type: ignore[dict-item]
        if json_schema is not None:
            body["format"] = json_schema
        elif json_mode:
            body["format"] = "json"
        data = post_json(
            self._http, f"{self._base}/api/chat", headers={}, body=body, provider="Ollama"
        )
        content = (data.get("message") or {}).get("content")
        if not content:
            raise TransientLlmError("Ollama returned an empty answer")
        return str(content)
