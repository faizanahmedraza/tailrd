"""Send only the facts that matter for this job when they would not all fit the model's context.

Structure always stays (every role, degree, skill, language and confirmed answer, with dates);
only lower-ranked detail lines (bullets, education notes, projects, interests) are left out. The
writer's output is still checked against the full ledger, and the left-out ids are reported.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field

from tailrd.config import Settings
from tailrd.llm.payload import Ledger, LedgerEntry
from tailrd.models.jd import JobDescription
from tailrd.models.profile import Profile
from tailrd.profile.store import ProfileStore

_DETAIL = re.compile(r"\.(?:b|n)\d+$")
CHARS_PER_CTX_TOKEN = 1.5  # facts may use about 40 percent of an Ollama context window


@dataclass
class Selection:
    ledger: Ledger
    omitted: list[str] = field(default_factory=list)

    def warning(self) -> str | None:
        if not self.omitted:
            return None
        shown = ", ".join(self.omitted[:8]) + (" ..." if len(self.omitted) > 8 else "")
        return (
            f"To fit the AI model's context, {len(self.omitted)} less relevant detail lines "
            f"were not sent ({shown}). Nothing was removed from your profile."
        )


EvidenceSelector = Callable[[Ledger, JobDescription], Selection]
Ranker = Callable[[str], dict[str, float]]  # query -> ledger id -> relevance (higher is better)


def budget_for(settings: Settings) -> int | None:
    """Characters of facts per request, or None for no limit."""
    if settings.rag_budget_chars > 0:
        return settings.rag_budget_chars
    if settings.llm_provider == "ollama":
        return int(settings.ollama_num_ctx * CHARS_PER_CTX_TOKEN)
    return None


def job_query(jd: JobDescription) -> str:
    parts = [jd.role_title, *(r.text for r in jd.must_have), *jd.keywords]
    parts += [r.text for r in jd.nice_to_have]
    return " ".join(p for p in parts if p)


def _parent(entry_id: str) -> str:
    return entry_id.split(".", 1)[0]


def select_evidence(
    ledger: Ledger,
    jd: JobDescription,
    budget: int,
    rank: Ranker,
    trimmable_ids: set[str] | None = None,
) -> Selection:
    """Drop the least relevant detail lines until the rendered facts fit `budget` characters."""
    if len(ledger.render()) <= budget:
        return Selection(ledger)
    extra = trimmable_ids or set()
    scores = rank(job_query(jd))
    order = {e.id: i for i, e in enumerate(ledger.entries)}
    candidates = [e for e in ledger.entries if _DETAIL.search(e.id) or e.id in extra]
    # least relevant first; among equals, later (older) lines go first
    candidates.sort(key=lambda e: (scores.get(e.id, 0.0), -order[e.id]))
    per_parent: dict[str, int] = {}
    for e in ledger.entries:
        if _DETAIL.search(e.id):
            per_parent[_parent(e.id)] = per_parent.get(_parent(e.id), 0) + 1
    kept: list[LedgerEntry] = list(ledger.entries)
    omitted: list[str] = []
    size = len(ledger.render())
    for e in candidates:
        if size <= budget:
            break
        parent = _parent(e.id)
        if _DETAIL.search(e.id) and per_parent.get(parent, 0) <= 1:
            continue  # keep at least one line per role or degree
        kept.remove(e)
        omitted.append(e.id)
        size -= len(f"[{e.id}] {e.text}") + 1
        if _DETAIL.search(e.id):
            per_parent[parent] -= 1
    return Selection(Ledger(kept), omitted)


def make_selector(
    settings: Settings, profile: Profile, store: ProfileStore | None = None
) -> EvidenceSelector | None:
    """A selector for this run, or None when every fact fits (no budget)."""
    budget = budget_for(settings)
    if budget is None:
        return None
    projects = {p.id for p in profile.projects}
    interests = {f"int-{i}" for i in range(1, len(profile.interests) + 1)}
    cache: dict[str, dict[str, float]] = {}

    def rank(query: str) -> dict[str, float]:
        if query not in cache:
            from tailrd.rag.retriever import open_retriever

            retriever, _warnings = open_retriever(settings, profile, store)
            hits = retriever.search(query, ("fact",), limit=500)
            cache[query] = {h.doc.id.removeprefix("fact:"): h.score for h in hits}
        return cache[query]

    def select(ledger: Ledger, jd: JobDescription) -> Selection:
        return select_evidence(ledger, jd, budget, rank, projects | interests)

    return select
