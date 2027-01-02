"""The review panel as a CrewAI crew (optional extra `tailrd[crew]`).

Containment rules:
- Every model call goes through `TailrdCrewLLM`, which calls Tailrd's own `GuardedLlmClient`.
  CrewAI's LiteLLM-based `LLM` class is never used (banned by lint).
- Telemetry, tracing and tracking are switched off before CrewAI is imported, and the tests run
  the crew with every socket blocked.
- The agents have no tools, no delegation and no memory. CrewAI stores task outputs on disk by
  default; that store is cleared after every run, so no application text stays behind.
"""

from __future__ import annotations

import os
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from typing import TYPE_CHECKING, Any

from pydantic import PrivateAttr

from tailrd.errors import LlmSchemaError
from tailrd.llm.base import LlmClient, LlmRequest, parse_reply
from tailrd.review.panel import CRITICS, Critic, EngineName, NoteList, ReviewInput, task_text

if TYPE_CHECKING:
    from crewai import Crew

QUIET_ENV = {
    "OTEL_SDK_DISABLED": "true",
    "CREWAI_DISABLE_TELEMETRY": "true",
    "CREWAI_DISABLE_TRACKING": "true",
    "CREWAI_TRACING_ENABLED": "false",
}


def quiet_crewai() -> None:
    """Force telemetry off. Set on every run, so nothing the user's shell sets can turn it on."""
    os.environ.update(QUIET_ENV)


def _split(messages: str | list[dict[str, Any]]) -> tuple[str, str]:
    """CrewAI's chat messages as one system text and one user text for Tailrd's client."""
    if isinstance(messages, str):
        return "", messages
    system = [str(m.get("content") or "") for m in messages if m.get("role") == "system"]
    rest = [
        (f"{m.get('role')}: " if m.get("role") == "assistant" else "") + str(m.get("content") or "")
        for m in messages
        if m.get("role") != "system"
    ]
    return "\n\n".join(system), "\n\n".join(rest)


def _llm_class() -> type[Any]:
    quiet_crewai()
    from crewai.llms.base_llm import BaseLLM

    class TailrdCrewLLM(BaseLLM):  # type: ignore[misc]
        """A CrewAI LLM that sends every request through Tailrd's guarded client."""

        provider: str = "tailrd"
        llm_type: str = "tailrd"
        _client: LlmClient | None = PrivateAttr(default=None)

        def call(
            self,
            messages: str | list[dict[str, Any]],
            tools: Any = None,
            callbacks: Any = None,
            available_functions: Any = None,
            from_task: Any = None,
            from_agent: Any = None,
            response_model: Any = None,
        ) -> str:
            if self._client is None:  # pragma: no cover - always bound by make_crew_llm
                raise RuntimeError("TailrdCrewLLM is not bound to a client")
            system, user = _split(messages)
            return self._client.complete_text(LlmRequest(system, user, "write", 0.3))

        def supports_function_calling(self) -> bool:
            return False

        def supports_stop_words(self) -> bool:
            return False

    return TailrdCrewLLM


def make_crew_llm(client: LlmClient) -> Any:
    """`TailrdCrewLLM` bound to the guarded client."""
    llm = _llm_class()(model="tailrd-guarded")
    llm._client = client
    return llm


def build_crew(client: LlmClient, inp: ReviewInput) -> tuple[Crew, list[Critic]]:
    quiet_crewai()
    from crewai import Agent, Crew, Process, Task

    llm = make_crew_llm(client)
    user = task_text(inp)
    agents, tasks = [], []
    for critic in CRITICS:
        agent = Agent(
            role=critic.name, goal=critic.goal, backstory=critic.prompt, llm=llm, tools=[],
            allow_delegation=False, memory=False, verbose=False, max_iter=2,
        )  # fmt: skip
        agents.append(agent)
        tasks.append(
            Task(
                description=user,
                expected_output='One JSON object: {"notes": [...]} as described above.',
                agent=agent,
                context=[],  # each critic judges on its own
            )
        )
    crew = Crew(
        agents=agents, tasks=tasks, process=Process.sequential, memory=False, verbose=False,
        tracing=False,
    )  # fmt: skip
    return crew, list(CRITICS)


def clear_task_store(crew: Crew) -> None:
    """Delete the task outputs CrewAI saved on disk during the run."""
    handler = getattr(crew, "_task_output_handler", None)
    if handler is not None:
        handler.reset()


class CrewPanel:
    name: EngineName = "crew"

    def __init__(self, llm: LlmClient) -> None:
        self.llm = llm  # already a GuardedLlmClient

    def review(self, inp: ReviewInput) -> list[tuple[Critic, NoteList]]:
        crew, critics = build_crew(self.llm, inp)
        try:
            # Own thread: CrewAI refuses a thread with a running event loop, and the open PDF
            # browser (Playwright) keeps one running in ours.
            with ThreadPoolExecutor(max_workers=1) as pool:
                out = pool.submit(copy_context().run, crew.kickoff).result()
        finally:
            clear_task_store(crew)
        found: list[tuple[Critic, NoteList]] = []
        for critic, task_out in zip(critics, out.tasks_output, strict=True):
            try:
                found.append((critic, parse_reply(task_out.raw, NoteList)))
            except (LlmSchemaError, ValueError):
                found.append((critic, NoteList()))  # an unreadable answer is just no notes
        return found
