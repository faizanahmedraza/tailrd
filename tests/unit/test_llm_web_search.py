"""Unit tests for provider web search adapters and plan-limit / billing errors."""

from __future__ import annotations

import json

import httpx
import pytest
from pydantic import BaseModel, Field

from tailrd.errors import PlanLimitError
from tailrd.llm.anthropic import AnthropicClient
from tailrd.llm.base import LlmRequest
from tailrd.llm.gemini import GeminiClient
from tailrd.llm.openai_compat import OpenAICompatClient


class _Item(BaseModel):
    url: str
    title: str


class _List(BaseModel):
    jobs: list[_Item] = Field(default_factory=list)


def test_gemini_search_web_and_grounding_sources() -> None:
    seen: list[dict[str, object]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content.decode("utf-8")))
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {
                                    "text": json.dumps(
                                        {
                                            "jobs": [
                                                {"url": "https://acme.de/jobs/1", "title": "Dev"}
                                            ]
                                        }
                                    )
                                }
                            ]
                        },
                        "groundingMetadata": {
                            "groundingChunks": [
                                {"web": {"uri": "https://acme.de/jobs/1", "title": "Dev at Acme"}}
                            ]
                        },
                    }
                ]
            },
        )

    client = GeminiClient(
        api_key="k",
        extract_model="gemini-3.1-flash-lite",
        write_model="gemini-3.5-flash",
        http=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    reply = client.search_web(LlmRequest("sys", "user"), _List)
    assert seen[0]["tools"] == [{"google_search": {}}]
    assert reply.data.jobs[0].url == "https://acme.de/jobs/1"
    assert reply.sources[0].title == "Dev at Acme"


def test_openai_search_web_responses_api() -> None:
    seen_urls: list[str] = []
    seen_bodies: list[dict[str, object]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_urls.append(str(request.url))
        seen_bodies.append(json.loads(request.content.decode("utf-8")))
        return httpx.Response(
            200,
            json={
                "output": [
                    {
                        "type": "message",
                        "content": [
                            {
                                "type": "output_text",
                                "text": json.dumps(
                                    {"jobs": [{"url": "https://beta.io/jobs/2", "title": "MLE"}]}
                                ),
                                "annotations": [
                                    {
                                        "type": "url_citation",
                                        "url": "https://beta.io/jobs/2",
                                        "title": "MLE",
                                    }
                                ],
                            }
                        ],
                    }
                ]
            },
        )

    client = OpenAICompatClient(
        api_key="k",
        extract_model="gpt-4.1-mini",
        write_model="gpt-4.1",
        http=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    reply = client.search_web(LlmRequest("sys", "user"), _List)
    assert seen_urls[0].endswith("/responses")
    assert seen_bodies[0]["tools"] == [{"type": "web_search"}]
    assert reply.data.jobs[0].title == "MLE"
    assert reply.sources[0].url == "https://beta.io/jobs/2"


def test_anthropic_search_web_and_tool_plan_error() -> None:
    def ok_handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        assert body["tools"][0]["type"] == "web_search_20250305"
        return httpx.Response(
            200,
            json={
                "content": [
                    {
                        "type": "web_search_tool_result",
                        "content": [
                            {
                                "type": "web_search_result",
                                "url": "https://gamma.ai/job",
                                "title": "Eng",
                            }
                        ],
                    },
                    {
                        "type": "text",
                        "text": json.dumps(
                            {"jobs": [{"url": "https://gamma.ai/job", "title": "Eng"}]}
                        ),
                    },
                ]
            },
        )

    client = AnthropicClient(
        api_key="k",
        extract_model="claude-haiku-4-5",
        write_model="claude-sonnet-4-5",
        http=httpx.Client(transport=httpx.MockTransport(ok_handler)),
    )
    reply = client.search_web(LlmRequest("sys", "user"), _List)
    assert reply.data.jobs[0].url == "https://gamma.ai/job"
    assert reply.sources[0].url == "https://gamma.ai/job"

    def disabled_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "content": [
                    {
                        "type": "web_search_tool_result",
                        "content": {
                            "type": "web_search_tool_result_error",
                            "error_code": "unavailable",
                        },
                    },
                    {"type": "text", "text": "{}"},
                ]
            },
        )

    disabled_client = AnthropicClient(
        api_key="k",
        extract_model="claude-haiku-4-5",
        write_model="claude-sonnet-4-5",
        http=httpx.Client(transport=httpx.MockTransport(disabled_handler)),
    )
    with pytest.raises(PlanLimitError, match=r"credits|billing|enabled"):
        disabled_client.search_web(LlmRequest("sys", "user"), _List)


@pytest.mark.parametrize(
    ("status", "body"),
    [
        (402, '{"error": {"message": "Payment required"}}'),
        (
            429,
            '{"error": {"code": "insufficient_quota", "message": "You exceeded your current quota"}}',
        ),
        (400, '{"error": {"message": "Your credit balance is too low to access the API"}}'),
        (403, '{"error": {"message": "Search grounding is not enabled on your plan"}}'),
    ],
)
def test_plan_limit_error_fails_fast_without_retry(status: int, body: str) -> None:
    calls = 0

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(status, text=body)

    client = OpenAICompatClient(
        api_key="k",
        extract_model="gpt-4.1-mini",
        write_model="gpt-4.1",
        http=httpx.Client(transport=httpx.MockTransport(handler)),
        max_attempts=4,
        sleep=lambda _s: None,
    )
    with pytest.raises(PlanLimitError, match=r"credits|billing|plan"):
        client.search_web(LlmRequest("sys", "user"), _List)
    assert calls == 1
