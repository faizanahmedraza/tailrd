"""The per-profile search index: SQLite FTS5 (BM25) plus optional vectors (sqlite-vec)."""

from __future__ import annotations

import hashlib
import importlib
import re
import sqlite3
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path

import httpx

from tailrd.logging_setup import get_logger
from tailrd.rag.corpus import Doc, Kind
from tailrd.rag.embed import Embedder

log = get_logger(__name__)
SCHEMA_VERSION = "1"
_TOKEN = re.compile(r"\w{2,}", re.UNICODE)
MAX_QUERY_TOKENS = 64


def _hash(doc: Doc) -> str:
    raw = "\x1f".join((doc.kind, doc.text, doc.label, doc.extra))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


# Common English and German function words: they match almost every line and carry no meaning.
STOPWORDS = frozenset(
    [
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "by",
        "for",
        "from",
        "has",
        "have",
        "in",
        "is",
        "it",
        "its",
        "of",
        "on",
        "or",
        "our",
        "the",
        "their",
        "this",
        "that",
        "to",
        "was",
        "we",
        "were",
        "will",
        "with",
        "you",
        "your",
        "any",
        "all",
        "can",
        "do",
        "how",
        "what",
        "which",
        "who",
        "per",
        "via",
        "into",
        "over",
        "than",
        "der",
        "die",
        "das",
        "den",
        "dem",
        "des",
        "ein",
        "eine",
        "einen",
        "einem",
        "einer",
        "und",
        "oder",
        "mit",
        "von",
        "zu",
        "zur",
        "zum",
        "im",
        "in",
        "ist",
        "sind",
        "für",
        "auf",
        "bei",
        "als",
        "auch",
        "aus",
        "an",
        "am",
        "wir",
        "sie",
        "ihr",
        "ihre",
        "unser",
        "unsere",
        "sich",
        "wie",
        "was",
        "welche",
        "haben",
        "hat",
    ]
)


def query_tokens(text: str) -> list[str]:
    seen: dict[str, None] = {}
    for t in _TOKEN.findall(text.lower()):
        if t not in STOPWORDS:
            seen.setdefault(t, None)
    return list(seen)[:MAX_QUERY_TOKENS]


def _serialize(vec: Sequence[float]) -> bytes:
    import struct

    return struct.pack(f"{len(vec)}f", *vec)


class RagIndex:
    def __init__(self, path: Path) -> None:
        self.path = path

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.path)
        try:
            self.has_vectors = self._load_vec(conn)
            self._ensure_schema(conn)
            yield conn
            conn.commit()
        finally:
            conn.close()

    @staticmethod
    def _load_vec(conn: sqlite3.Connection) -> bool:
        try:
            sqlite_vec = importlib.import_module("sqlite_vec")
            conn.enable_load_extension(True)
            sqlite_vec.load(conn)
            conn.enable_load_extension(False)
            return True
        except (ImportError, AttributeError, sqlite3.Error):
            return False

    @staticmethod
    def _ensure_schema(conn: sqlite3.Connection) -> None:
        conn.execute("CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT)")
        row = conn.execute("SELECT value FROM meta WHERE key = 'schema'").fetchone()
        if row is not None and row[0] == SCHEMA_VERSION:
            return
        conn.executescript(
            """
            DROP TABLE IF EXISTS docs;
            DROP TABLE IF EXISTS docs_fts;
            CREATE TABLE docs (
                id TEXT PRIMARY KEY, kind TEXT NOT NULL, text TEXT NOT NULL,
                label TEXT NOT NULL, extra TEXT NOT NULL, hash TEXT NOT NULL,
                emb BLOB, emb_model TEXT
            );
            CREATE VIRTUAL TABLE docs_fts USING fts5(
                id UNINDEXED, kind UNINDEXED, text, tokenize = 'unicode61 remove_diacritics 2'
            );
            """
        )
        conn.execute("INSERT OR REPLACE INTO meta VALUES ('schema', ?)", (SCHEMA_VERSION,))

    def sync(self, docs: list[Doc], embedder: Embedder | None = None) -> list[str]:
        """Bring the index in line with `docs`; only new or changed docs are (re)embedded.
        Returns warnings (an embedding failure leaves keyword search working)."""
        warnings: list[str] = []
        wanted = {d.id: d for d in docs}
        with self._connect() as conn:
            current = dict(conn.execute("SELECT id, hash FROM docs").fetchall())
            gone = [i for i in current if i not in wanted]
            changed = [d for d in docs if current.get(d.id) != _hash(d)]
            for doc_id in [*gone, *(d.id for d in changed)]:
                conn.execute("DELETE FROM docs WHERE id = ?", (doc_id,))
                conn.execute("DELETE FROM docs_fts WHERE id = ?", (doc_id,))
            for d in changed:
                conn.execute(
                    "INSERT INTO docs (id, kind, text, label, extra, hash) VALUES (?,?,?,?,?,?)",
                    (d.id, d.kind, d.text, d.label, d.extra, _hash(d)),
                )
                conn.execute(
                    "INSERT INTO docs_fts (id, kind, text) VALUES (?,?,?)", (d.id, d.kind, d.text)
                )
            if embedder is not None and self.has_vectors:
                todo = conn.execute(
                    "SELECT id, text FROM docs WHERE emb IS NULL OR emb_model IS NOT ?",
                    (embedder.name,),
                ).fetchall()
                if todo:
                    try:
                        vectors = embedder.embed([t for _, t in todo])
                    except httpx.HTTPError as exc:
                        log.warning("Embedding failed, keyword search only: %s", exc)
                        warnings.append("Meaning-based search is unavailable right now.")
                    else:
                        for (doc_id, _), vec in zip(todo, vectors, strict=True):
                            conn.execute(
                                "UPDATE docs SET emb = ?, emb_model = ? WHERE id = ?",
                                (_serialize(vec), embedder.name, doc_id),
                            )
        return warnings

    def docs(self, ids: Sequence[str]) -> dict[str, Doc]:
        if not ids:
            return {}
        marks = ",".join("?" * len(ids))
        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT id, kind, text, label, extra FROM docs WHERE id IN ({marks})",  # noqa: S608 - placeholders only
                list(ids),
            ).fetchall()
        return {r[0]: Doc(r[0], r[1], r[2], r[3], r[4]) for r in rows}

    def keyword(self, query: str, kinds: Sequence[Kind], limit: int) -> list[str]:
        """Ids ranked by BM25 (best first). Any shared word counts."""
        tokens = query_tokens(query)
        if not tokens or not kinds:
            return []
        match = " OR ".join('"' + t.replace('"', '""') + '"' for t in tokens)
        marks = ",".join("?" * len(kinds))
        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT id FROM docs_fts WHERE docs_fts MATCH ? AND kind IN ({marks}) "  # noqa: S608 - placeholders only
                "ORDER BY bm25(docs_fts), id LIMIT ?",
                [match, *kinds, limit],
            ).fetchall()
        return [r[0] for r in rows]

    def vector(
        self, query_vec: Sequence[float], model: str, kinds: Sequence[Kind], limit: int
    ) -> list[tuple[str, float]]:
        """(id, cosine similarity) ranked best first. Empty without sqlite-vec or vectors."""
        if not kinds:
            return []
        marks = ",".join("?" * len(kinds))
        with self._connect() as conn:
            if not self.has_vectors:
                return []
            rows = conn.execute(
                f"SELECT id, vec_distance_cosine(emb, ?) AS d FROM docs "  # noqa: S608 - placeholders only
                f"WHERE emb IS NOT NULL AND emb_model = ? AND kind IN ({marks}) "
                "ORDER BY d, id LIMIT ?",
                [_serialize(query_vec), model, *kinds, limit],
            ).fetchall()
        return [(r[0], 1.0 - float(r[1])) for r in rows]
