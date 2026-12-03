"""One application run as a LangGraph state graph.

The graph is compiled without a checkpointer: its state holds the rendered PDFs and the open
renderer is passed in the runtime context, and neither may be written to disk.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.runtime import Runtime

from tailrd.generate.cv_writer import CvRun, cv_finish, cv_needs_repair, cv_repair
from tailrd.models.documents import Lang
from tailrd.pipeline import (
    LanguageRun,
    RendererFactory,
    RunResult,
    RunSetup,
    finalize_run,
    finish_language,
    languages_of,
    review_runs,
    start_cv,
)
from tailrd.render.pdf import PdfRenderer
from tailrd.review.panel import PanelResult

RECURSION_LIMIT = 60


class GenState(TypedDict, total=False):
    langs: list[Lang]
    index: int
    cv_run: CvRun
    repair_stopped: bool  # the model gave no answer to a repair request
    runs: list[LanguageRun]
    review: PanelResult | None  # second opinions, when asked for
    result: RunResult


@dataclass
class GenContext:
    setup: RunSetup
    renderer: PdfRenderer


def _lang(state: GenState) -> Lang:
    return state["langs"][state["index"]]


def plan(state: GenState, runtime: Runtime[GenContext]) -> GenState:
    return {"langs": languages_of(runtime.context.setup.options.language), "index": 0, "runs": []}


def write_cv(state: GenState, runtime: Runtime[GenContext]) -> GenState:
    return {"cv_run": start_cv(runtime.context.setup, _lang(state)), "repair_stopped": False}


def repair_cv(state: GenState) -> GenState:
    run = state["cv_run"]
    return {"cv_run": run, "repair_stopped": not cv_repair(run)}


def after_check(state: GenState) -> Literal["repair_cv", "finish_language"]:
    if not state.get("repair_stopped") and cv_needs_repair(state["cv_run"]):
        return "repair_cv"
    return "finish_language"


def finish(state: GenState, runtime: Runtime[GenContext]) -> GenState:
    ctx = runtime.context
    done = finish_language(ctx.setup, ctx.renderer, _lang(state), cv_finish(state["cv_run"]))
    return {"runs": [*state["runs"], done], "index": state["index"] + 1}


def next_language(state: GenState) -> Literal["write_cv", "review"]:
    return "write_cv" if state["index"] < len(state["langs"]) else "review"


def review(state: GenState, runtime: Runtime[GenContext]) -> GenState:
    return {"review": review_runs(runtime.context.setup, state["runs"])}


def finalize(state: GenState, runtime: Runtime[GenContext]) -> GenState:
    return {"result": finalize_run(runtime.context.setup, state["runs"], state.get("review"))}


def build_generation_graph() -> CompiledStateGraph[GenState, GenContext, GenState, GenState]:
    g = StateGraph(GenState, context_schema=GenContext)
    g.add_node("plan", plan)
    g.add_node("write_cv", write_cv)
    g.add_node("repair_cv", repair_cv)
    g.add_node("finish_language", finish)
    g.add_node("review", review)
    g.add_node("finalize", finalize)
    g.add_edge(START, "plan")
    g.add_edge("plan", "write_cv")
    g.add_conditional_edges("write_cv", after_check)
    g.add_conditional_edges("repair_cv", after_check)
    g.add_conditional_edges("finish_language", next_language)
    g.add_edge("review", "finalize")
    g.add_edge("finalize", END)
    return g.compile(checkpointer=False)  # never saved, even inside the checkpointed job flow


def run_generation_graph(setup: RunSetup, renderer_factory: RendererFactory) -> RunResult:
    graph = build_generation_graph()
    with renderer_factory() as renderer:
        out = graph.invoke(
            {},
            {"recursion_limit": RECURSION_LIMIT},
            context=GenContext(setup, renderer),
        )
    result: RunResult = out["result"]
    return result
