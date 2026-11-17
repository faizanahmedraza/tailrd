"""Deterministic client for tests and for running the pipeline without a provider."""

from __future__ import annotations

from collections.abc import Callable

from tailrd.llm.base import LlmRequest, T, WebSearchReply, WebSearchSource, extract_json_text


class FakeLlmClient:
    """Returns handler(req) for every call and records all requests."""

    provider = "fake"
    is_local = True

    def __init__(
        self,
        handler: Callable[[LlmRequest], str] | None = None,
        sources: tuple[WebSearchSource, ...] = (),
    ) -> None:
        self._handler = handler or (lambda _req: "{}")
        self._sources = sources
        self.requests: list[LlmRequest] = []

    def complete_text(self, req: LlmRequest) -> str:
        self.requests.append(req)
        return self._handler(req)

    def complete_json(self, req: LlmRequest, schema: type[T]) -> T:
        self.requests.append(req)
        return schema.model_validate_json(extract_json_text(self._handler(req)))

    def search_web(self, req: LlmRequest, schema: type[T]) -> WebSearchReply[T]:
        data = self.complete_json(req, schema)
        return WebSearchReply(data=data, sources=self._sources)
