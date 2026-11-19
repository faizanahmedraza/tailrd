import json
from collections.abc import Callable

import httpx
import pytest
from pydantic import BaseModel

from tailrd.errors import LlmSchemaError, LlmUnavailableError
from tailrd.llm.anthropic import AnthropicClient
from tailrd.llm.base import LlmRequest
from tailrd.llm.fake import FakeLlmClient
from tailrd.llm.gemini import GeminiClient
from tailrd.llm.ollama import OllamaClient
from tailrd.llm.openai_compat import OpenAICompatClient

REQ = LlmRequest(system="sys", user="hi", task="extract")


class Out(BaseModel):
    name: str


def client_with(
    handler: Callable[[httpx.Request], httpx.Response], cls: type = GeminiClient, **kw: object
):  # type: ignore[no-untyped-def]
    http = httpx.Client(transport=httpx.MockTransport(handler))
    sleeps: list[float] = []
    extra: dict[str, object] = {} if cls is OllamaClient else {"api_key": "k"}
    c = cls(extract_model="e", write_model="w", http=http, sleep=sleeps.append, **extra, **kw)
    return c, sleeps


def gemini_ok(text: str) -> httpx.Response:
    return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": text}]}}]})


def test_retry_then_success() -> None:
    calls = []

    def handler(req: httpx.Request) -> httpx.Response:
        calls.append(req)
        return httpx.Response(429) if len(calls) == 1 else gemini_ok("hello")

    c, sleeps = client_with(handler)
    assert c.complete_text(REQ) == "hello"
    assert len(calls) == 2 and len(sleeps) == 1


def test_auth_error_does_not_retry() -> None:
    calls = []

    def handler(req: httpx.Request) -> httpx.Response:
        calls.append(req)
        return httpx.Response(401)

    c, _ = client_with(handler)
    with pytest.raises(LlmUnavailableError, match="API key"):
        c.complete_text(REQ)
    assert len(calls) == 1


def test_gives_up_after_max_attempts() -> None:
    c, sleeps = client_with(lambda r: httpx.Response(503), max_attempts=3)
    with pytest.raises(LlmUnavailableError):
        c.complete_text(REQ)
    assert len(sleeps) == 2


def test_schema_failure_triggers_one_corrective_retry() -> None:
    bodies: list[str] = []
    replies = iter(["not json", '```json\n{"name": "Ada"}\n```'])

    def handler(req: httpx.Request) -> httpx.Response:
        bodies.append(req.content.decode())
        return gemini_ok(next(replies))

    c, _ = client_with(handler)
    assert c.complete_json(REQ, Out).name == "Ada"
    assert "previous reply was invalid" in bodies[1]


def test_schema_failure_twice_raises() -> None:
    c, _ = client_with(lambda r: gemini_ok("nope"))
    with pytest.raises(LlmSchemaError):
        c.complete_json(REQ, Out)


LETTER_SLIP = """{
  "paragraphs": [
    {
      "text": "I am applying, with {braces} and a \\"quote\\".",
      "source_ids": ["exp.1", "skill.2"],
    },
    {
      "text": "Second paragraph.",
      "source_ids": ["exp.1"]
    }
  }
}"""


class Paragraph(BaseModel):
    text: str
    source_ids: list[str] = []


class Draft(BaseModel):
    paragraphs: list[Paragraph] = []


def test_a_missing_array_bracket_and_trailing_comma_are_repaired_without_a_retry() -> None:
    calls: list[int] = []

    def handler(req: httpx.Request) -> httpx.Response:
        calls.append(1)
        return gemini_ok(LETTER_SLIP)

    c, _ = client_with(handler)
    draft = c.complete_json(REQ, Draft)
    assert [p.text for p in draft.paragraphs] == [
        'I am applying, with {braces} and a "quote".',
        "Second paragraph.",
    ]
    assert len(calls) == 1


def test_a_reply_cut_off_in_the_middle_is_closed() -> None:
    cut = '{"paragraphs": [{"text": "One.", "source_ids": ["a", "b"]}, {"text": "Two", "source_ids": ["c"'
    c, _ = client_with(lambda r: gemini_ok(cut + "}"))
    assert [p.text for p in c.complete_json(REQ, Draft).paragraphs] == ["One.", "Two"]


def test_gemini_request_shape() -> None:
    seen: dict[str, object] = {}

    def handler(req: httpx.Request) -> httpx.Response:
        seen["url"] = str(req.url)
        seen["key"] = req.headers.get("x-goog-api-key")
        seen["body"] = json.loads(req.content)
        return gemini_ok('{"name": "x"}')

    c, _ = client_with(handler)
    c.complete_json(REQ, Out)
    assert seen["url"].endswith("/models/e:generateContent")  # type: ignore[union-attr]
    assert seen["key"] == "k"
    assert "key=" not in str(seen["url"])
    assert seen["body"]["generationConfig"]["responseMimeType"] == "application/json"  # type: ignore[index]


def test_openai_shape() -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        assert req.headers["authorization"] == "Bearer k"
        assert json.loads(req.content)["response_format"] == {"type": "json_object"}
        return httpx.Response(200, json={"choices": [{"message": {"content": '{"name": "o"}'}}]})

    c, _ = client_with(handler, OpenAICompatClient)
    assert c.complete_json(REQ, Out).name == "o"


def test_anthropic_shape() -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        assert req.headers["x-api-key"] == "k"
        assert "anthropic-version" in req.headers
        assert "temperature" not in json.loads(req.content)
        return httpx.Response(200, json={"content": [{"type": "text", "text": '{"name": "a"}'}]})

    c, _ = client_with(handler, AnthropicClient)
    assert c.complete_json(REQ, Out).name == "a"


def test_ollama_strips_think_and_is_local() -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        body = json.loads(req.content)
        assert body["format"] == Out.model_json_schema()
        return httpx.Response(200, json={"message": {"content": '<think>hmm</think>{"name": "l"}'}})

    c, _ = client_with(handler, OllamaClient)
    assert c.is_local
    assert c.complete_json(REQ, Out).name == "l"


def test_fake_client_records_requests() -> None:
    fake = FakeLlmClient(lambda r: '{"name": "f"}')
    assert fake.complete_json(REQ, Out).name == "f"
    assert fake.requests == [REQ]
