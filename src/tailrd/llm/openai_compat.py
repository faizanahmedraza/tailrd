"""OpenAI-compatible adapter (OpenAI, and any server that speaks /chat/completions)."""

from __future__ import annotations

from collections.abc import Callable

import httpx

from tailrd.llm.base import BaseLlmClient, LlmRequest, T, WebSearchReply, WebSearchSource
from tailrd.llm.http import post_json
from tailrd.llm.retry import TransientLlmError, call_with_retry

DEFAULT_BASE = "https://api.openai.com/v1"


class OpenAICompatClient(BaseLlmClient):
    provider = "openai"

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
        body: dict[str, object] = {
            "model": model,
            "temperature": req.temperature,
            "messages": [
                {"role": "system", "content": req.system},
                {"role": "user", "content": req.user},
            ],
        }
        if req.max_output_tokens:
            body["max_tokens"] = req.max_output_tokens
        if json_mode:
            body["response_format"] = {"type": "json_object"}
        data = post_json(
            self._http,
            f"{self._base}/chat/completions",
            headers={"Authorization": f"Bearer {self._key}"},
            body=body,
            provider="OpenAI",
        )
        choices = data.get("choices") or []
        content = (choices[0].get("message") or {}).get("content") if choices else None
        if not content:
            raise TransientLlmError("OpenAI returned an empty answer")
        return str(content)

    def search_web(self, req: LlmRequest, schema: type[T]) -> WebSearchReply[T]:
        model = self._models[req.task]
        body: dict[str, object] = {
            "model": model,
            "instructions": self._search_system(req, schema),
            "input": req.user,
            "tools": [{"type": "web_search"}],
        }
        if req.max_output_tokens:
            body["max_output_tokens"] = req.max_output_tokens
        data = call_with_retry(
            lambda: post_json(
                self._http,
                f"{self._base}/responses",
                headers={"Authorization": f"Bearer {self._key}"},
                body=body,
                provider="OpenAI",
                feature="web search",
            ),
            max_attempts=self._max_attempts,
            sleep=self._sleep,
        )
        texts: list[str] = []
        sources: list[WebSearchSource] = []
        for item in data.get("output") or []:
            if not isinstance(item, dict) or item.get("type") != "message":
                continue
            for part in item.get("content") or []:
                if not isinstance(part, dict) or part.get("type") != "output_text":
                    continue
                texts.append(str(part.get("text", "")))
                for ann in part.get("annotations") or []:
                    if (
                        isinstance(ann, dict)
                        and ann.get("type") == "url_citation"
                        and ann.get("url")
                    ):
                        sources.append(
                            WebSearchSource(url=str(ann["url"]), title=str(ann.get("title", "")))
                        )
        text = "".join(texts).strip() or str(data.get("output_text") or "").strip()
        if not text:
            raise TransientLlmError("OpenAI returned an empty answer")
        parsed = self._parse_search_json(text, schema, req)
        return WebSearchReply(data=parsed, sources=tuple(sources))
