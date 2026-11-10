"""Anthropic adapter (Messages API)."""

from __future__ import annotations

from collections.abc import Callable

import httpx

from tailrd.llm.base import BaseLlmClient, LlmRequest
from tailrd.llm.http import post_json
from tailrd.llm.retry import TransientLlmError

DEFAULT_BASE = "https://api.anthropic.com/v1"
API_VERSION = "2023-06-01"


class AnthropicClient(BaseLlmClient):
    provider = "anthropic"

    def __init__(
        self,
        *,
        api_key: str,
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
        self._key = api_key
        self._base = (base_url or DEFAULT_BASE).rstrip("/")
        self._http = http or httpx.Client(timeout=120.0)

    def _send(self, req: LlmRequest, model: str, json_mode: bool) -> str:
        body = {
            "model": model,
            "max_tokens": req.max_output_tokens or 4096,
            "temperature": req.temperature,
            "system": req.system,
            "messages": [{"role": "user", "content": req.user}],
        }
        data = post_json(
            self._http,
            f"{self._base}/messages",
            headers={"x-api-key": self._key, "anthropic-version": API_VERSION},
            body=body,
            provider="Anthropic",
        )
        blocks = data.get("content") or []
        text = "".join(str(b.get("text", "")) for b in blocks if b.get("type") == "text")
        if not text:
            raise TransientLlmError("Anthropic returned an empty answer")
        return text
