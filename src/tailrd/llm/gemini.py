"""Gemini adapter (Google AI Studio API key)."""

from __future__ import annotations

from collections.abc import Callable

import httpx

from tailrd.errors import LlmUnavailableError
from tailrd.llm.base import BaseLlmClient, LlmRequest
from tailrd.llm.http import post_json
from tailrd.llm.retry import TransientLlmError

DEFAULT_BASE = "https://generativelanguage.googleapis.com/v1beta"


class GeminiClient(BaseLlmClient):
    provider = "gemini"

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
        config: dict[str, object] = {"temperature": req.temperature}
        if req.max_output_tokens:
            config["maxOutputTokens"] = req.max_output_tokens
        if json_mode:
            config["responseMimeType"] = "application/json"
        body = {
            "systemInstruction": {"parts": [{"text": req.system}]},
            "contents": [{"role": "user", "parts": [{"text": req.user}]}],
            "generationConfig": config,
        }
        data = post_json(
            self._http,
            f"{self._base}/models/{model}:generateContent",
            headers={"x-goog-api-key": self._key},
            body=body,
            provider="Gemini",
        )
        candidates = data.get("candidates") or []
        if not candidates:
            reason = (data.get("promptFeedback") or {}).get("blockReason", "no candidates")
            raise LlmUnavailableError(
                "Gemini returned no answer (the request may have been blocked).", detail=str(reason)
            )
        parts = (candidates[0].get("content") or {}).get("parts") or []
        text = "".join(str(p.get("text", "")) for p in parts)
        if not text:
            raise TransientLlmError("Gemini returned an empty answer")
        return text
