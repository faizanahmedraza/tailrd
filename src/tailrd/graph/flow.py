"""The job flow as a checkpointed LangGraph graph: questions -> answers -> options -> generate.

One thread per job draft (`thread_id = draft_id`), saved in `data/graph.db`. The flow pauses
(`interrupt`) for the user's answers and again for the options, so it can be resumed from another
process or after a restart. The state holds only small, serialisable data; the run itself goes
through `pipeline.run_application` (the in-memory generation graph).

Any existing draft can be driven by the flow: it starts from the draft record, so drafts made
before the flow existed need no migration.
"""

from __future__ import annotations

import sqlite3
import types
import typing
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager
from dataclasses import asdict, dataclass, field
from datetime import date
from typing import Any, Literal

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.runtime import Runtime
from langgraph.types import Command, interrupt
from pydantic import BaseModel, Field

from tailrd.apply import collect_answers
from tailrd.config import Settings
from tailrd.errors import ProfileValidationError
from tailrd.gaps.detector import detect_gaps
from tailrd.gaps.service import AnswerChoice, record_for_draft
from tailrd.jd.drafts import DraftRecord, DraftStore
from tailrd.llm.base import LlmClient
from tailrd.models.documents import ApplicationOptions, RunSummary
from tailrd.models.gaps import Gap, Question
from tailrd.models.profile import AnswerRecord, Profile
from tailrd.pipeline import RendererFactory, _default_renderer, run_application, summarize_run
from tailrd.profile.answers import AnswersLog
from tailrd.profile.store import ProfileStore
from tailrd.render.engine import TemplateRegistry

Waiting = Literal["questions", "options"]


class FlowState(BaseModel):
    draft_id: str
    questions: list[Gap] = Field(default_factory=list)
    recorded: list[AnswerRecord] = Field(default_factory=list)  # the last batch of answers
    options: ApplicationOptions | None = None
    use_ai: bool = True
    summary: RunSummary | None = None


@dataclass
class FlowContext:
    settings: Settings
    llm: Callable[[Settings], LlmClient | None]
    registry: TemplateRegistry = field(default_factory=TemplateRegistry)
    renderer_factory: RendererFactory = _default_renderer
    today: Callable[[], date] = date.today

    @property
    def drafts(self) -> DraftStore:
        return DraftStore(self.settings.data_dir / "drafts")

    @property
    def store(self) -> ProfileStore:
        return ProfileStore(self.settings.profile_dir)


def _draft_and_profile(ctx: FlowContext, draft_id: str) -> tuple[DraftRecord, Profile]:
    record = ctx.drafts.load(draft_id)
    if record is None:
        raise ProfileValidationError("That job was not found. Read it again first.")
    if record.jd is None:
        raise ProfileValidationError("Supply the company and job title first.")
    profile = ctx.store.load()
    if profile is None:
        raise ProfileValidationError(
            "No profile yet. Import a CV first: tailrd profile import <file>"
        )
    return record, profile


# ---- nodes -----------------------------------------------------------------------------------


def load(state: FlowState, runtime: Runtime[FlowContext]) -> dict[str, Any]:
    ctx = runtime.context
    record, profile = _draft_and_profile(ctx, state.draft_id)
    assert record.jd is not None  # noqa: S101 - checked in _draft_and_profile
    log = AnswersLog(ctx.store.answers_path)
    handled = {r.question_key for r in record.answers}
    gaps = [
        g
        for g in detect_gaps(
            profile, record.jd, log.answered(only_saved=True), log.known_gaps(), ctx.today()
        )
        if g.question.key not in handled
    ]
    return {"questions": gaps}


def ask(state: FlowState, runtime: Runtime[FlowContext]) -> dict[str, Any]:
    if not state.questions:
        return {"recorded": []}
    reply = interrupt(
        {
            "waiting_for": "questions",
            "questions": [g.question.model_dump() for g in state.questions],
        }
    )
    choices = [AnswerChoice(**c) for c in (reply or {}).get("choices", [])]
    ctx = runtime.context
    record, _profile = _draft_and_profile(ctx, state.draft_id)
    records = record_for_draft(ctx.drafts, ctx.store, record, state.questions, choices)
    return {"recorded": records, "questions": []}


def choose(state: FlowState) -> dict[str, Any]:
    reply = interrupt({"waiting_for": "options"})
    return {
        "options": ApplicationOptions.model_validate(reply["options"]),
        "use_ai": bool(reply.get("use_ai", True)),
    }


def generate(state: FlowState, runtime: Runtime[FlowContext]) -> dict[str, Any]:
    ctx = runtime.context
    record, profile = _draft_and_profile(ctx, state.draft_id)
    assert record.jd is not None and state.options is not None  # noqa: S101 - set by earlier nodes
    inputs = collect_answers(AnswersLog(ctx.store.answers_path), record.answers)
    result = run_application(
        ctx.settings, profile, record.jd, state.options,
        ctx.llm(ctx.settings) if state.use_ai else None,
        answers=inputs.answers, answer_keys=inputs.answer_keys, known_gaps=inputs.known_gaps,
        registry=ctx.registry, renderer_factory=ctx.renderer_factory,
    )  # fmt: skip
    record.generated = True
    ctx.drafts.save(record)
    return {"summary": summarize_run(result, ctx.settings, state.options)}


def build_flow_graph() -> StateGraph[FlowState, FlowContext, FlowState, FlowState]:
    g = StateGraph(FlowState, context_schema=FlowContext)
    g.add_node("load", load)
    g.add_node("ask_questions", ask)
    g.add_node("choose_options", choose)
    g.add_node("generate", generate)
    g.add_edge(START, "load")
    g.add_edge("load", "ask_questions")
    g.add_edge("ask_questions", "choose_options")
    g.add_edge("choose_options", "generate")
    g.add_edge("generate", END)
    return g


# ---- checkpoint serialisation ----------------------------------------------------------------


def _model_types(model: type[BaseModel], seen: set[type[BaseModel]]) -> None:
    """Every pydantic model reachable from `model`, so the checkpoint may restore exactly those."""
    if model in seen:
        return
    seen.add(model)
    stack: list[Any] = [f.annotation for f in model.model_fields.values()]
    while stack:
        t = stack.pop()
        if isinstance(t, type) and issubclass(t, BaseModel):
            _model_types(t, seen)
        elif isinstance(t, types.UnionType) or typing.get_origin(t) is not None:
            stack.extend(typing.get_args(t))


def allowed_types() -> list[tuple[str, str]]:
    seen: set[type[BaseModel]] = set()
    _model_types(FlowState, seen)
    return sorted((m.__module__, m.__name__) for m in seen)


# ---- driver ----------------------------------------------------------------------------------


@dataclass
class FlowStatus:
    waiting_for: Waiting | None
    questions: list[Question]
    recorded: list[AnswerRecord]
    summary: RunSummary | None


class JobFlow:
    def __init__(self, ctx: FlowContext) -> None:
        self.ctx = ctx
        self.path = ctx.settings.data_dir / "graph.db"

    @contextmanager
    def _graph(
        self,
    ) -> Iterator[
        tuple[CompiledStateGraph[FlowState, FlowContext, FlowState, FlowState], SqliteSaver]
    ]:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path, check_same_thread=False)) as conn:
            saver = SqliteSaver(
                conn, serde=JsonPlusSerializer(allowed_msgpack_modules=allowed_types())
            )
            yield build_flow_graph().compile(checkpointer=saver), saver

    @staticmethod
    def _config(draft_id: str) -> RunnableConfig:
        return {"configurable": {"thread_id": draft_id}, "recursion_limit": 25}

    def status(self, draft_id: str) -> FlowStatus | None:
        with self._graph() as (graph, _saver):
            return self._status(graph, draft_id)

    def _status(
        self, graph: CompiledStateGraph[FlowState, FlowContext, FlowState, FlowState], draft_id: str
    ) -> FlowStatus | None:
        snap = graph.get_state(self._config(draft_id))
        if not snap.values:
            return None
        values = FlowState.model_validate(snap.values)
        waiting: Waiting | None = None
        for item in snap.interrupts:
            kind = (item.value or {}).get("waiting_for")
            if kind in ("questions", "options"):
                waiting = kind
        questions = [g.question for g in values.questions] if waiting == "questions" else []
        return FlowStatus(waiting, questions, values.recorded, values.summary)

    def _invoke(self, draft_id: str, value: FlowState | Command[Any]) -> FlowStatus:
        with self._graph() as (graph, _saver):
            graph.invoke(value, self._config(draft_id), context=self.ctx)
            status = self._status(graph, draft_id)
        if status is None:  # pragma: no cover - invoke always leaves a checkpoint
            raise ProfileValidationError("The job flow could not be saved.")
        return status

    def start(self, draft_id: str, *, restart: bool = False) -> FlowStatus:
        """Continue the draft's flow, or start it (again, after a finished run)."""
        current = self.status(draft_id)
        if current is not None and current.waiting_for is not None and not restart:
            return current
        with self._graph() as (_graph, saver):
            saver.delete_thread(draft_id)
        return self._invoke(draft_id, FlowState(draft_id=draft_id))

    def answer(self, draft_id: str, choices: list[AnswerChoice]) -> FlowStatus:
        status = self.start(draft_id)
        if status.waiting_for != "questions":
            return FlowStatus(status.waiting_for, [], [], status.summary)
        return self._invoke(draft_id, Command(resume={"choices": [asdict(c) for c in choices]}))

    def generate(
        self, draft_id: str, options: ApplicationOptions, use_ai: bool = True
    ) -> FlowStatus:
        status = self.start(draft_id)
        if status.waiting_for == "questions":  # unanswered questions stay unanswered
            status = self._invoke(draft_id, Command(resume={"choices": []}))
        if status.waiting_for != "options":  # pragma: no cover - the graph always asks next
            raise ProfileValidationError("This job is not ready to generate.")
        return self._invoke(
            draft_id,
            Command(resume={"options": options.model_dump(mode="json"), "use_ai": use_ai}),
        )


def mermaid() -> str:
    """Both graphs as Mermaid diagrams (for `tailrd graph show` and the docs)."""
    from tailrd.graph.generation import build_generation_graph

    flow = build_flow_graph().compile().get_graph().draw_mermaid()
    gen = build_generation_graph().get_graph().draw_mermaid()
    return f"%% Job flow (checkpointed)\n{flow}\n%% Application run (in memory)\n{gen}"
