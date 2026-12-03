"""Hybrid search: BM25 and vector ranks fused with reciprocal-rank fusion."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

import httpx

from tailrd.config import Settings
from tailrd.models.profile import Profile
from tailrd.profile.answers import AnswersLog
from tailrd.profile.store import ProfileStore
from tailrd.rag.corpus import Doc, Kind, build_corpus
from tailrd.rag.embed import Embedder, embedder_for
from tailrd.rag.index import RagIndex
from tailrd.tracker.repo import TrackerRepo

RRF_K = 60


@dataclass(frozen=True)
class Hit:
    doc: Doc
    score: float  # fused rank score, higher is better
    similarity: float | None = None  # cosine similarity when a vector matched


class Retriever:
    def __init__(self, index: RagIndex, embedder: Embedder | None = None) -> None:
        self.index = index
        self.embedder = embedder

    def search(self, query: str, kinds: Sequence[Kind], limit: int = 10) -> list[Hit]:
        pool = max(limit * 3, 30)
        fused: dict[str, float] = {}
        for rank, doc_id in enumerate(self.index.keyword(query, kinds, pool)):
            fused[doc_id] = fused.get(doc_id, 0.0) + 1.0 / (RRF_K + rank + 1)
        sims: dict[str, float] = {}
        if self.embedder is not None and query.strip():
            try:
                qvec = self.embedder.embed([query])[0]
            except httpx.HTTPError:
                qvec = []
            if qvec:
                for rank, (doc_id, sim) in enumerate(
                    self.index.vector(qvec, self.embedder.name, kinds, pool)
                ):
                    sims[doc_id] = sim
                    fused[doc_id] = fused.get(doc_id, 0.0) + 1.0 / (RRF_K + rank + 1)
        best = sorted(fused, key=lambda i: (-fused[i], i))[:limit]
        docs = self.index.docs(best)
        return [Hit(docs[i], fused[i], sims.get(i)) for i in best if i in docs]


def open_retriever(
    settings: Settings,
    profile: Profile,
    store: ProfileStore | None = None,
    *,
    embedder: Embedder | None = None,
    use_embeddings: bool = True,
) -> tuple[Retriever, list[str]]:
    """Index the active profile's facts, answers and the tracker, then return a retriever.
    Without an explicit `embedder`, the local Ollama embedder is used when it is available."""
    store = store or ProfileStore(settings.profile_dir)
    chosen = embedder or (embedder_for(settings) if use_embeddings else None)
    index = RagIndex(store.index_path)
    records = AnswersLog(store.answers_path).load()
    apps = TrackerRepo(settings.data_dir / "tailrd.db").list_all()
    warnings = index.sync(build_corpus(profile, records, apps), chosen)
    return Retriever(index, chosen), warnings
