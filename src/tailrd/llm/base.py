"""LLM client protocol, request type, and shared JSON handling."""

from __future__ import annotations

import json
import re
from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Generic, Literal, Protocol, TypeVar, runtime_checkable

from pydantic import BaseModel, ValidationError

from tailrd.errors import LlmSchemaError
from tailrd.llm.retry import call_with_retry

T = TypeVar("T", bound=BaseModel)

Task = Literal["extract", "write"]


@dataclass(frozen=True)
class LlmRequest:
    system: str
    user: str
    task: Task = "write"
    temperature: float = 0.2
    max_output_tokens: int | None = None


class LlmClient(Protocol):
    provider: str
    is_local: bool

    def complete_text(self, req: LlmRequest) -> str: ...

    def complete_json(self, req: LlmRequest, schema: type[T]) -> T: ...


@dataclass(frozen=True)
class WebSearchSource:
    url: str
    title: str = ""


@dataclass(frozen=True)
class WebSearchReply(Generic[T]):
    data: T
    sources: tuple[WebSearchSource, ...] = ()


@runtime_checkable
class WebSearchClient(Protocol):
    provider: str
    is_local: bool

    def search_web(self, req: LlmRequest, schema: type[T]) -> WebSearchReply[T]: ...


_THINK = re.compile(r"<think>.*?</think>", re.DOTALL)
_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)


def extract_json_text(raw: str) -> str:
    text = _FENCE.sub("", _THINK.sub("", raw).strip()).strip()
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end <= start:
        raise ValueError("no JSON object found in the reply")
    return text[start : end + 1]


def repair_json(text: str) -> str:
    """Fix the slips models make: a missing or extra closing bracket, a cut-off end, trailing commas."""
    out: list[str] = []
    stack: list[str] = []
    in_string = escaped = False

    def close(opener: str) -> None:
        while out and (out[-1].isspace() or out[-1] == ","):
            out.pop()
        out.append("}" if opener == "{" else "]")

    for ch in text:
        if in_string:
            out.append(ch)
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
        elif ch == '"':
            in_string = True
            out.append(ch)
        elif ch in "{[":
            stack.append(ch)
            out.append(ch)
        elif ch in "}]":
            opener = "{" if ch == "}" else "["
            if opener not in stack:
                continue  # a closer with nothing to close
            while stack[-1] != opener:
                close(stack.pop())
            close(stack.pop())
            if not stack:
                break
        else:
            out.append(ch)
    if in_string:
        out.append('"')
    while stack:
        close(stack.pop())
    return "".join(out)


def parse_reply(raw: str, schema: type[T]) -> T:
    text = extract_json_text(raw)
    try:
        return schema.model_validate_json(text)
    except ValidationError as exc:
        if any(e["type"] == "json_invalid" for e in exc.errors()):
            return schema.model_validate_json(repair_json(text))
        raise


class BaseLlmClient(ABC):
    provider: str = "base"
    is_local: bool = False

    def __init__(
        self,
        *,
        extract_model: str,
        write_model: str,
        max_attempts: int = 4,
        sleep: Callable[[float], None] | None = None,
    ) -> None:
        self._models: dict[str, str] = {"extract": extract_model, "write": write_model}
        self._max_attempts = max_attempts
        self._sleep = sleep

    @abstractmethod
    def _send(self, req: LlmRequest, model: str, json_mode: bool) -> str:
        """One provider call. Raise TransientLlmError or LlmUnavailableError."""

    def _send_structured(self, req: LlmRequest, model: str, json_schema: dict[str, Any]) -> str:
        """One provider call constrained to a JSON Schema; defaults to plain json_mode."""
        return self._send(req, model, json_mode=True)

    def _call(
        self, req: LlmRequest, json_mode: bool, json_schema: dict[str, Any] | None = None
    ) -> str:
        model = self._models[req.task]
        if json_schema is not None:
            return call_with_retry(
                lambda: self._send_structured(req, model, json_schema),
                max_attempts=self._max_attempts,
                sleep=self._sleep,
            )
        return call_with_retry(
            lambda: self._send(req, model, json_mode),
            max_attempts=self._max_attempts,
            sleep=self._sleep,
        )

    def complete_text(self, req: LlmRequest) -> str:
        return _THINK.sub("", self._call(req, json_mode=False)).strip()

    def complete_json(self, req: LlmRequest, schema: type[T]) -> T:
        schema_dict = schema.model_json_schema()
        schema_text = json.dumps(schema_dict, ensure_ascii=False)
        system = (
            f"{req.system}\n\nReturn only one JSON object, no prose and no code fences, "
            f"that validates against this JSON Schema:\n{schema_text}"
        )
        current = LlmRequest(system, req.user, req.task, req.temperature, req.max_output_tokens)
        last_error = ""
        for attempt in range(2):
            raw = self._call(current, json_mode=True, json_schema=schema_dict)
            try:
                return parse_reply(raw, schema)
            except (ValueError, ValidationError) as exc:
                last_error = str(exc)
                if attempt == 0:
                    current = LlmRequest(
                        system,
                        f"{req.user}\n\nYour previous reply was invalid: {last_error[:800]}\n"
                        "Reply again with only the corrected JSON object.",
                        req.task,
                        req.temperature,
                        req.max_output_tokens,
                    )
        raise LlmSchemaError(
            "The AI model returned a reply in the wrong format twice. Try again or switch model.",
            detail=last_error,
        )

    def _search_system(self, req: LlmRequest, schema: type[T]) -> str:
        schema_text = json.dumps(schema.model_json_schema(), ensure_ascii=False)
        return (
            f"{req.system}\n\nReturn only one JSON object, no prose and no code fences, "
            f"that validates against this JSON Schema:\n{schema_text}"
        )

    def _parse_search_json(self, raw: str, schema: type[T], req: LlmRequest) -> T:
        try:
            return parse_reply(raw, schema)
        except (ValueError, ValidationError) as exc:
            repair = LlmRequest(
                "Reformat the user's text into valid JSON matching the schema. "
                "Do not invent or change any job links or facts.",
                f"Previous reply was invalid JSON ({str(exc)[:400]}):\n\n{raw[:8000]}",
                task="extract",
                temperature=0.0,
                max_output_tokens=req.max_output_tokens,
            )
            return self.complete_json(repair, schema)
