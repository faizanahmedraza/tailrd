"""LLM client protocol, request type, and shared JSON handling."""

from __future__ import annotations

import json
import re
from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal, Protocol, TypeVar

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


_THINK = re.compile(r"<think>.*?</think>", re.DOTALL)
_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)


def extract_json_text(raw: str) -> str:
    text = _FENCE.sub("", _THINK.sub("", raw).strip()).strip()
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end <= start:
        raise ValueError("no JSON object found in the reply")
    return text[start : end + 1]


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

    def _call(self, req: LlmRequest, json_mode: bool) -> str:
        model = self._models[req.task]
        return call_with_retry(
            lambda: self._send(req, model, json_mode),
            max_attempts=self._max_attempts,
            sleep=self._sleep,
        )

    def complete_text(self, req: LlmRequest) -> str:
        return _THINK.sub("", self._call(req, json_mode=False)).strip()

    def complete_json(self, req: LlmRequest, schema: type[T]) -> T:
        schema_text = json.dumps(schema.model_json_schema(), ensure_ascii=False)
        system = (
            f"{req.system}\n\nReturn only one JSON object, no prose and no code fences, "
            f"that validates against this JSON Schema:\n{schema_text}"
        )
        current = LlmRequest(system, req.user, req.task, req.temperature, req.max_output_tokens)
        last_error = ""
        for attempt in range(2):
            raw = self._call(current, json_mode=True)
            try:
                return schema.model_validate_json(extract_json_text(raw))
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
