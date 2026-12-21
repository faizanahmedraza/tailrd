"""Text written by the agent that drives Tailrd over MCP (on the user's own plan, no API key).

A tool that needs text stops with `TextNeeded`. The agent reads the request, submits its reply and
calls the tool again; the run then repeats with the replies it already has. Prompts, fact check,
style check and layout are the same as with any other client.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field

from pydantic import BaseModel, ValidationError

from tailrd.errors import ProfileValidationError
from tailrd.llm.base import LlmRequest, T, Task, parse_reply


class TextNeeded(Exception):  # noqa: N818 - a pause, not an error
    """Not a TailrdError on purpose: the writers turn those into a template letter."""

    def __init__(self, request_id: str, task: Task) -> None:
        super().__init__(request_id)
        self.request_id = request_id
        self.task = task


@dataclass
class AgentDesk:
    """Requests waiting for the agent and the replies it gave, for one server process."""

    # shortcut: kept in memory, so a server restart loses unfinished text; save if that hurts.
    requests: dict[str, tuple[LlmRequest, type[BaseModel] | None]] = field(default_factory=dict)
    replies: dict[str, str] = field(default_factory=dict)
    pages: dict[tuple[str, str], tuple[str, str | None]] = field(default_factory=dict)

    def request(self, request_id: str) -> tuple[LlmRequest, type[BaseModel] | None]:
        found = self.requests.get(request_id)
        if found is None:
            raise ProfileValidationError(
                "No text is waiting under that id. Call the tool that needed it again."
            )
        return found

    def submit(self, request_id: str, reply: str) -> None:
        _req, schema = self.request(request_id)
        if not reply.strip():
            raise ProfileValidationError("The reply is empty.")
        if schema is not None:
            try:
                parse_reply(reply, schema)
            except ValidationError as exc:
                wrong = "; ".join(
                    f"{'.'.join(map(str, e['loc'])) or 'reply'}: {e['msg']}"
                    for e in exc.errors(include_input=False)[:5]
                )
                raise ProfileValidationError(
                    f"The reply does not fit reply_schema ({wrong})."
                ) from exc
            except ValueError as exc:
                raise ProfileValidationError("The reply must be one JSON object.") from exc
        self.replies[request_id] = reply


class AgentLlmClient:
    """Answers from the desk; stops the run when a reply is still missing."""

    provider = "agent"
    is_local = False

    def __init__(self, desk: AgentDesk) -> None:
        self._desk = desk
        self._used: set[str] = set()

    def _reply(self, req: LlmRequest, schema: type[BaseModel] | None) -> str:
        name = schema.__name__ if schema else ""
        key = "\0".join((name, req.system, req.user))
        request_id = hashlib.sha256(key.encode()).hexdigest()[:12]
        self._used.add(request_id)
        if request_id not in self._desk.replies:
            self._desk.requests[request_id] = (req, schema)
            raise TextNeeded(request_id, req.task)
        return self._desk.replies[request_id]

    def complete_text(self, req: LlmRequest) -> str:
        return self._reply(req, None)

    def complete_json(self, req: LlmRequest, schema: type[T]) -> T:
        return parse_reply(self._reply(req, schema), schema)

    def finish(self) -> None:
        """Forget this run's texts, so the next run asks for new ones."""
        for request_id in self._used:
            self._desk.requests.pop(request_id, None)
            self._desk.replies.pop(request_id, None)
        self._desk.pages.clear()
