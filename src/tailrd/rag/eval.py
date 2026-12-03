"""Retrieval evaluation (`tailrd rag eval`): are the facts a job needs kept under a tight budget?

The bundled set is a made-up profile and three jobs (EN data, DE backend, EN platform) with the
detail lines a human marked as relevant. Recall = relevant lines kept / relevant lines.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from tailrd.jd.extractor import extract_jd
from tailrd.llm.payload import build_ledger
from tailrd.models.profile import Profile
from tailrd.paths import RAG_EVAL_DIR
from tailrd.rag.corpus import fact_docs
from tailrd.rag.embed import Embedder
from tailrd.rag.evidence import select_evidence
from tailrd.rag.index import RagIndex
from tailrd.rag.retriever import Retriever

TARGET_RECALL = 0.9


@dataclass
class CaseResult:
    name: str
    recall: float
    budget: int
    kept: int
    omitted: list[str] = field(default_factory=list)
    missed: list[str] = field(default_factory=list)


def load_eval(directory: Path = RAG_EVAL_DIR) -> tuple[Profile, list[dict[str, object]]]:
    profile = Profile.model_validate_json((directory / "profile.json").read_text(encoding="utf-8"))
    cases = json.loads((directory / "cases.json").read_text(encoding="utf-8"))["cases"]
    return profile, list(cases)


def run_eval(
    work_dir: Path, embedder: Embedder | None = None, directory: Path = RAG_EVAL_DIR
) -> list[CaseResult]:
    profile, cases = load_eval(directory)
    ledger = build_ledger(profile)
    index = RagIndex(work_dir / "eval_index.db")
    index.sync(fact_docs(ledger), embedder)
    retriever = Retriever(index, embedder)

    def rank(query: str) -> dict[str, float]:
        hits = retriever.search(query, ("fact",), limit=500)
        return {h.doc.id.removeprefix("fact:"): h.score for h in hits}

    trimmable = {p.id for p in profile.projects} | {
        f"int-{i}" for i in range(1, len(profile.interests) + 1)
    }
    results = []
    for case in cases:
        jd = extract_jd(str(case["job"]), None).jd
        budget = int(len(ledger.render()) * float(str(case["budget_ratio"])))
        sel = select_evidence(ledger, jd, budget, rank, trimmable)
        kept = sel.ledger.ids()
        relevant = [str(r) for r in case["relevant"]]  # type: ignore[attr-defined]
        missed = [r for r in relevant if r not in kept]
        results.append(
            CaseResult(
                name=str(case["name"]),
                recall=(len(relevant) - len(missed)) / len(relevant) if relevant else 1.0,
                budget=budget,
                kept=len(kept),
                omitted=sel.omitted,
                missed=missed,
            )
        )
    return results


def mean_recall(results: list[CaseResult]) -> float:
    return sum(r.recall for r in results) / len(results) if results else 0.0
