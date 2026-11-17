"""Gemini adapter (Google AI Studio API key)."""

from __future__ import annotations

from collections.abc import Callable

import httpx

from tailrd.errors import LlmUnavailableError
from tailrd.llm.base import BaseLlmClient, LlmRequest, T, WebSearchReply, WebSearchSource
from tailrd.llm.http import post_json
from tailrd.llm.retry import TransientLlmError, call_with_retry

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

    def search_web(self, req: LlmRequest, schema: type[T]) -> WebSearchReply[T]:
        model = self._models[req.task]
        config: dict[str, object] = {"temperature": req.temperature}
        if req.max_output_tokens:
            config["maxOutputTokens"] = req.max_output_tokens
        body = {
            "systemInstruction": {"parts": [{"text": self._search_system(req, schema)}]},
            "contents": [{"role": "user", "parts": [{"text": req.user}]}],
            "tools": [{"google_search": {}}],
            "generationConfig": config,
        }
        data = call_with_retry(
            lambda: post_json(
                self._http,
                f"{self._base}/models/{model}:generateContent",
                headers={"x-goog-api-key": self._key},
                body=body,
                provider="Gemini",
                feature="web search",
            ),
            max_attempts=self._max_attempts,
            sleep=self._sleep,
        )
        candidates = data.get("candidates") or []
        if not candidates:
            reason = (data.get("promptFeedback") or {}).get("blockReason", "no candidates")
            raise LlmUnavailableError(
                "Gemini returned no answer (the request may have been blocked).", detail=str(reason)
            )
        cand = candidates[0]
        parts = (cand.get("content") or {}).get("parts") or []
        text = "".join(str(p.get("text", "")) for p in parts)
        if not text:
            raise TransientLlmError("Gemini returned an empty answer")
        sources: list[WebSearchSource] = []
        meta = cand.get("groundingMetadata") or {}
        for chunk in meta.get("groundingChunks") or []:
            web = chunk.get("web") if isinstance(chunk, dict) else None
            if isinstance(web, dict) and web.get("uri"):
                sources.append(
                    WebSearchSource(url=str(web["uri"]), title=str(web.get("title", "")))
                )
        parsed = self._parse_search_json(text, schema, req)
        return WebSearchReply(data=parsed, sources=tuple(sources))
