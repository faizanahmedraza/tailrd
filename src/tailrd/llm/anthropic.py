"""Anthropic adapter (Messages API)."""

from __future__ import annotations

from collections.abc import Callable

import httpx

from tailrd.errors import PlanLimitError
from tailrd.llm.base import BaseLlmClient, LlmRequest, T, WebSearchReply, WebSearchSource
from tailrd.llm.http import post_json
from tailrd.llm.retry import TransientLlmError, call_with_retry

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
            "max_tokens": req.max_output_tokens or 20000,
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
            btypes = [b.get("type") for b in blocks if isinstance(b, dict)]
            raise TransientLlmError(
                f"Anthropic returned an empty answer (stop_reason={data.get('stop_reason')}, blocks={btypes})"
            )
        return text

    def search_web(self, req: LlmRequest, schema: type[T]) -> WebSearchReply[T]:
        model = self._models[req.task]
        body: dict[str, object] = {
            "model": model,
            "max_tokens": req.max_output_tokens or 20000,
            "system": self._search_system(req, schema),
            "tools": [{"type": "web_search_20250305", "name": "web_search", "max_uses": 5}],
            "messages": [{"role": "user", "content": req.user}],
        }
        data = call_with_retry(
            lambda: post_json(
                self._http,
                f"{self._base}/messages",
                headers={"x-api-key": self._key, "anthropic-version": API_VERSION},
                body=body,
                provider="Anthropic",
                feature="web search",
            ),
            max_attempts=self._max_attempts,
            sleep=self._sleep,
        )
        blocks = data.get("content") or []
        texts: list[str] = []
        sources: list[WebSearchSource] = []
        search_error_code = ""
        for b in blocks:
            if not isinstance(b, dict):
                continue
            btype = b.get("type")
            if btype == "text":
                texts.append(str(b.get("text", "")))
                for cit in b.get("citations") or []:
                    if isinstance(cit, dict) and cit.get("url"):
                        sources.append(
                            WebSearchSource(url=str(cit["url"]), title=str(cit.get("title", "")))
                        )
            elif btype == "web_search_tool_result":
                content = b.get("content")
                if isinstance(content, list):
                    for item in content:
                        if isinstance(item, dict) and item.get("url"):
                            sources.append(
                                WebSearchSource(
                                    url=str(item["url"]), title=str(item.get("title", ""))
                                )
                            )
                elif (
                    isinstance(content, dict)
                    and content.get("type") == "web_search_tool_result_error"
                ):
                    search_error_code = str(content.get("error_code", ""))
        if search_error_code == "too_many_requests" and not sources:
            raise TransientLlmError("Anthropic web search rate limit")
        if (
            search_error_code
            in ("unavailable", "billing_error", "not_enabled", "permission_denied")
            and not sources
        ):
            raise PlanLimitError(
                "Your Anthropic plan or organization does not have web search enabled (or "
                "requires additional credits/billing). Tailrd stopped here and did not run it. "
                "Enable web search in your Anthropic Console, or switch provider in Settings.",
                detail=f"web_search_tool_result_error: {search_error_code}",
            )
        text = "".join(texts).strip()
        if not text:
            raise TransientLlmError("Anthropic returned an empty answer")
        parsed = self._parse_search_json(text, schema, req)
        return WebSearchReply(data=parsed, sources=tuple(sources))
