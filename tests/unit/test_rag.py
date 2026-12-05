"""Phase 11: local search index, evidence selection, similar answers and applications."""

from __future__ import annotations

import json
import math
import re
from pathlib import Path

import httpx
import pytest

from tailrd import extras
from tailrd.config import Settings
from tailrd.jd.extractor import extract_jd
from tailrd.llm.payload import Ledger, build_ledger
from tailrd.models.application import Application
from tailrd.models.profile import AnswerRecord, Profile
from tailrd.paths import RAG_EVAL_DIR
from tailrd.profile.store import ProfileStore
from tailrd.rag.corpus import Doc, answer_docs, fact_docs, job_docs
from tailrd.rag.embed import OllamaEmbedder, embedder_for, embedder_status
from tailrd.rag.eval import TARGET_RECALL, mean_recall, run_eval
from tailrd.rag.evidence import budget_for, make_selector, select_evidence
from tailrd.rag.index import RagIndex
from tailrd.rag.retriever import Retriever
from tailrd.rag.similar import overlap, similar_answer, similar_applications, title_overlap

PROFILE = Profile.model_validate_json((RAG_EVAL_DIR / "profile.json").read_text(encoding="utf-8"))
VOCAB = ["sql", "python", "docker", "kubernetes", "aws", "dashboards", "power", "coffee", "tests"]


class WordEmbedder:
    """Deterministic bag-of-words vectors; counts how many texts it embedded."""

    name = "fake:words"

    def __init__(self, fail: bool = False) -> None:
        self.calls = 0
        self.fail = fail

    def embed(self, texts: list[str]) -> list[list[float]]:
        if self.fail:
            raise httpx.ConnectError("down")
        self.calls += len(texts)
        out = []
        for t in texts:
            words = re.findall(r"\w+", t.lower())
            v = [float(words.count(w)) for w in VOCAB] + [0.1]
            n = math.sqrt(sum(x * x for x in v))
            out.append([x / n for x in v])
        return out


def settings(tmp: Path, **env: str) -> Settings:
    return Settings(  # type: ignore[call-arg]
        _env_file=None, TAILRD_DATA_DIR=str(tmp / "data"), **{"TAILRD_LLM_PROVIDER": "fake", **env}
    )


# ---- index -----------------------------------------------------------------------------------


def test_sync_is_incremental_and_removes_stale_docs(tmp_path: Path) -> None:
    index = RagIndex(tmp_path / "i.db")
    emb = WordEmbedder()
    docs = fact_docs(build_ledger(PROFILE))
    index.sync(docs, emb)
    first = emb.calls
    assert first == (len(docs) if index.has_vectors else 0)
    index.sync(docs, emb)
    assert emb.calls == first  # nothing changed, nothing re-embedded
    changed = [Doc(docs[0].id, "fact", docs[0].text + " Kubernetes"), *docs[1:-1]]
    index.sync(changed, emb)
    assert emb.calls == (first + 1 if index.has_vectors else 0)
    stored = index.docs([d.id for d in docs])
    assert docs[-1].id not in stored
    assert "Kubernetes" in stored[docs[0].id].text


def test_keyword_search_finds_the_relevant_fact_first(tmp_path: Path) -> None:
    index = RagIndex(tmp_path / "i.db")
    index.sync(fact_docs(build_ledger(PROFILE)))
    hits = Retriever(index).search("Kubernetes AWS Docker", ("fact",), limit=3)
    assert hits[0].doc.id == "fact:exp-2.b2"
    assert all(h.similarity is None for h in hits)


def test_vectors_are_fused_and_report_similarity(tmp_path: Path) -> None:
    pytest.importorskip("sqlite_vec")
    index = RagIndex(tmp_path / "i.db")
    emb = WordEmbedder()
    index.sync(fact_docs(build_ledger(PROFILE)), emb)
    hits = Retriever(index, emb).search("power dashboards", ("fact",), limit=3)
    assert hits[0].doc.id == "fact:exp-1.b2"
    assert hits[0].similarity is not None and hits[0].similarity > 0.5


def test_embedding_failure_leaves_keyword_search(tmp_path: Path) -> None:
    index = RagIndex(tmp_path / "i.db")
    warnings = index.sync(fact_docs(build_ledger(PROFILE)), WordEmbedder(fail=True))
    assert warnings == ["Meaning-based search is unavailable right now."] or not index.has_vectors
    hits = Retriever(index, WordEmbedder(fail=True)).search("PostgreSQL", ("fact",))
    assert "fact:exp-2.b4" in [h.doc.id for h in hits[:3]]


def test_odd_queries_do_not_break_fts(tmp_path: Path) -> None:
    index = RagIndex(tmp_path / "i.db")
    index.sync(fact_docs(build_ledger(PROFILE)))
    r = Retriever(index)
    for q in ['"', "OR AND NOT", "C++ (senior) *", "", "Ã¤ ß 漢字"]:
        r.search(q, ("fact",))


# ---- evidence selection ----------------------------------------------------------------------


JD = extract_jd(
    "Platform Engineer at Deichtor Cloud GmbH.\n\nRequirements:\n- Kubernetes and Docker on AWS\n"
    "- GitLab CI and automated tests\n",
    None,
).jd


def ranks(tmp: Path) -> dict[str, float]:
    index = RagIndex(tmp / "i.db")
    index.sync(fact_docs(build_ledger(PROFILE)))
    hits = Retriever(index).search("Kubernetes Docker AWS GitLab tests", ("fact",), limit=500)
    return {h.doc.id.removeprefix("fact:"): h.score for h in hits}


def test_nothing_is_dropped_when_facts_fit(tmp_path: Path) -> None:
    ledger = build_ledger(PROFILE)
    sel = select_evidence(ledger, JD, 10**6, lambda _q: {})
    assert sel.ledger is ledger and sel.omitted == [] and sel.warning() is None


def test_least_relevant_details_go_first_and_structure_stays(tmp_path: Path) -> None:
    ledger = build_ledger(PROFILE)
    scores = ranks(tmp_path)
    budget = int(len(ledger.render()) * 0.6)
    sel = select_evidence(ledger, JD, budget, lambda _q: scores, {"proj-1", "proj-2"})
    kept = sel.ledger.ids()
    assert {"exp-2.b2", "exp-2.b3"} <= kept  # what the job asks for
    assert {"exp-1", "exp-2", "exp-3", "exp-4", "edu-1", "skill-1"} <= kept  # structure
    for role in ("exp-1", "exp-2", "exp-3", "exp-4"):
        assert any(i.startswith(role + ".b") for i in kept), role  # one line per role at least
    assert "exp-4.b1" in sel.omitted or "exp-4.b2" in sel.omitted
    assert len(sel.ledger.render()) <= budget
    assert sel.warning() and "Nothing was removed from your profile" in sel.warning()  # type: ignore[operator]


def test_budget_follows_the_provider(tmp_path: Path) -> None:
    assert budget_for(settings(tmp_path, TAILRD_LLM_PROVIDER="gemini")) is None
    assert budget_for(settings(tmp_path, TAILRD_LLM_PROVIDER="ollama")) == int(8192 * 1.5)
    assert budget_for(settings(tmp_path, TAILRD_RAG_BUDGET_CHARS="500")) == 500
    assert make_selector(settings(tmp_path, TAILRD_LLM_PROVIDER="gemini"), PROFILE) is None


def test_selector_uses_the_profile_index(tmp_path: Path) -> None:
    s = settings(tmp_path, TAILRD_RAG_BUDGET_CHARS="1400", TAILRD_RAG_EMBEDDER="off")
    store = ProfileStore(s.profile_dir)
    store.save(PROFILE)
    select = make_selector(s, PROFILE, store)
    assert select is not None
    sel = select(build_ledger(PROFILE), JD)
    assert sel.omitted and "exp-2.b2" in sel.ledger.ids()
    assert store.index_path.is_file()
    store.wipe(confirm=True)
    assert not store.index_path.exists()


def test_bundled_eval_reaches_target_recall(tmp_path: Path) -> None:
    results = run_eval(tmp_path)
    assert len(results) == 3
    assert mean_recall(results) >= TARGET_RECALL, [(r.name, r.missed) for r in results]


# ---- similar answers and applications --------------------------------------------------------


def record(key: str, question: str, answer: str | None, status: str = "answered") -> AnswerRecord:
    return AnswerRecord(id=key, question_key=key, question=question, answer=answer, status=status)  # type: ignore[arg-type]


def retriever_with(tmp: Path, records: list[AnswerRecord], apps: list[Application]) -> Retriever:
    index = RagIndex(tmp / "i.db")
    index.sync([*answer_docs(records), *job_docs(apps)])
    return Retriever(index)


def test_earlier_answer_to_the_same_or_a_similar_question(tmp_path: Path) -> None:
    r = retriever_with(
        tmp_path,
        [
            record(
                "permit:work_authorization", "Do you have a work permit for Germany?", "EU citizen"
            ),
            record("tool:kubernetes", "How many years have you used Kubernetes?", None, "skipped"),
        ],
        [],
    )
    same = similar_answer(r, "Do you have a work permit for Germany?", "permit:work_authorization")
    assert same is not None and same.answer == "EU citizen"
    alike = similar_answer(r, "Do you hold a valid work permit for Germany?", "permit:other")
    assert alike is not None and alike.key == "permit:work_authorization"
    assert similar_answer(r, "How many years of Kubernetes?", "tool:kubernetes") is None  # skipped
    assert similar_answer(r, "Which degree do you hold?", "degree:x") is None


def test_similar_applications_exclude_the_current_one(tmp_path: Path) -> None:
    apps = [
        Application(id=1, company="Elbufer", role="Senior Data Analyst", job_id="a", jd_hash="h1"),
        Application(id=2, company="Kranhaus", role="Backend Developer", job_id="b", jd_hash="h2"),
    ]
    r = retriever_with(tmp_path, [], apps)
    jd = extract_jd(
        "Data Analyst (m/w/d) at Nordwind GmbH, Hamburg\n\nYour tasks:\n"
        "- Build Power BI dashboards for our sales team every week\n"
        "- Write SQL queries against our data warehouse\n\nRequirements:\n"
        "- Two years of experience as a data analyst\n- Good English\n",
        None,
    ).jd
    found = similar_applications(r, jd)
    assert [a.application_id for a in found] == [1]
    assert similar_applications(r, jd, exclude_id=1) == []
    assert (
        title_overlap("Data Analyst (m/w/d) at Nordwind GmbH, Hamburg", "Senior Data Analyst") == 1
    )
    assert title_overlap("Backend Developer", "Frontend Developer") < 0.6
    assert overlap("Do you have a work permit?", "Do you have a valid work permit?") >= 0.5


# ---- embedder discovery (mock Ollama) --------------------------------------------------------


def ollama(models: list[str], embed_ok: bool = True) -> httpx.Client:
    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": m} for m in models]})
        if req.url.path == "/api/embed" and embed_ok:
            n = len(json.loads(req.content)["input"])
            return httpx.Response(200, json={"embeddings": [[0.1, 0.2]] * n})
        return httpx.Response(501)

    return httpx.Client(transport=httpx.MockTransport(handler))


def test_embedder_is_used_only_when_everything_is_in_place(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(extras, "_importable", lambda _m: True)
    s = settings(tmp_path)
    assert embedder_status(s, ollama([])).hint == "run: ollama pull bge-m3 (meaning-based search)"
    assert embedder_for(s, ollama(["qwen3:14b"])) is None
    found = embedder_for(s, ollama(["bge-m3:latest"]))
    assert isinstance(found, OllamaEmbedder) and found.embed(["a", "b"]) == [[0.1, 0.2]] * 2
    off = settings(tmp_path, TAILRD_RAG_EMBEDDER="off")
    assert embedder_for(off, ollama(["bge-m3"])) is None
    remote = settings(
        tmp_path, TAILRD_LLM_PROVIDER="ollama", TAILRD_LLM_BASE_URL="http://10.0.0.5:11434"
    )
    assert embedder_for(remote, ollama(["bge-m3"])) is None  # facts are embedded only locally
    monkeypatch.setattr(extras, "_importable", lambda _m: False)
    assert "pip install" in embedder_status(s, ollama(["bge-m3"])).hint


def test_ollama_errors_surface_as_http_errors() -> None:
    emb = OllamaEmbedder("bge-m3", http=ollama(["bge-m3"], embed_ok=False))
    with pytest.raises(httpx.HTTPError):
        emb.embed(["x"])


def test_scoring_never_uses_retrieval() -> None:
    src = Path(__file__).resolve().parents[2] / "src/tailrd/scoring"
    for f in src.glob("*.py"):
        assert "tailrd.rag" not in f.read_text(encoding="utf-8"), f.name


def test_ledger_type_is_reused() -> None:
    assert isinstance(build_ledger(PROFILE), Ledger)
