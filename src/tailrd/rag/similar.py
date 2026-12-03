"""Earlier answers to similar questions, and earlier applications to similar jobs.

Shown to the user as suggestions only: nothing is filled in or scored from them.
"""

from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass

from tailrd.config import Settings
from tailrd.logging_setup import get_logger
from tailrd.models.jd import JobDescription
from tailrd.models.profile import Profile
from tailrd.rag.index import query_tokens
from tailrd.rag.retriever import Hit, Retriever, open_retriever

log = get_logger(__name__)

ANSWER_SIMILARITY = 0.80  # cosine, with embeddings
JOB_SIMILARITY = 0.75
ANSWER_OVERLAP = 0.5  # word overlap (Jaccard), keywords only
JOB_OVERLAP = 0.6  # share of the shorter title's words found in the other


@dataclass(frozen=True)
class SimilarAnswer:
    key: str
    question: str
    answer: str


@dataclass(frozen=True)
class SimilarApplication:
    application_id: int
    label: str


def _words(text: str) -> set[str]:
    return {t for t in query_tokens(text) if len(t) >= 3}


def overlap(a: str, b: str) -> float:
    """Jaccard word overlap, for questions."""
    wa, wb = _words(a), _words(b)
    return len(wa & wb) / len(wa | wb) if wa and wb else 0.0


_GENDER = re.compile(r"\([^)]*\)")
_TITLE_TAIL = re.compile(r"\s+(?:at|bei|@|-|\||–)\s+.*$", re.IGNORECASE)


def title_words(title: str) -> set[str]:
    """Words of a job title without "(m/w/d)" and without "at <company>, <city>"."""
    return _words(_TITLE_TAIL.sub("", _GENDER.sub(" ", title)))


def title_overlap(a: str, b: str) -> float:
    wa, wb = title_words(a), title_words(b)
    return len(wa & wb) / min(len(wa), len(wb)) if wa and wb else 0.0


def _close(
    hit: Hit, query: str, against: str, sim_min: float, overlap_min: float, *, titles: bool = False
) -> bool:
    if hit.similarity is not None and hit.similarity >= sim_min:
        return True
    measure = title_overlap if titles else overlap
    return measure(query, against) >= overlap_min


def similar_answer(retriever: Retriever, question: str, key: str) -> SimilarAnswer | None:
    """The user's earlier answer to this question (asked again because it was not saved), or to
    a question that means the same."""
    exact = retriever.index.docs([f"answer:{key}"]).get(f"answer:{key}")
    if exact is not None:
        return SimilarAnswer(key, exact.extra, exact.label)
    for hit in retriever.search(question, ("answer",), limit=5):
        if _close(hit, question, hit.doc.extra, ANSWER_SIMILARITY, ANSWER_OVERLAP):
            return SimilarAnswer(hit.doc.id.removeprefix("answer:"), hit.doc.extra, hit.doc.label)
    return None


def similar_applications(
    retriever: Retriever, jd: JobDescription, exclude_id: int | None = None, limit: int = 3
) -> list[SimilarApplication]:
    query = f"{jd.role_title} at {jd.company}. " + " ".join(jd.keywords)
    out: list[SimilarApplication] = []
    for hit in retriever.search(query, ("job",), limit=10):
        app_id = int(hit.doc.id.removeprefix("job:"))
        if app_id == exclude_id:
            continue
        if _close(hit, jd.role_title, hit.doc.extra, JOB_SIMILARITY, JOB_OVERLAP, titles=True):
            out.append(SimilarApplication(app_id, hit.doc.label))
        if len(out) >= limit:
            break
    return out


@dataclass
class Hints:
    answers: dict[str, SimilarAnswer]  # question key -> earlier answer to a similar question
    applications: list[SimilarApplication]


def hints_for(
    settings: Settings,
    profile: Profile,
    jd: JobDescription,
    questions: list[tuple[str, str]],
    exclude_application: int | None = None,
) -> Hints:
    """Suggestions for the review page, CLI and MCP. A failure only means no suggestions."""
    try:
        retriever, _warnings = open_retriever(settings, profile)
        answers = {
            key: hit
            for key, text in questions
            if (hit := similar_answer(retriever, text, key)) is not None
        }
        apps = similar_applications(retriever, jd, exclude_application)
    except (sqlite3.Error, OSError):
        log.warning("Search index unavailable; no suggestions", exc_info=True)
        return Hints({}, [])
    return Hints(answers, apps)
