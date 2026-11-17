"""Single-slot SQLite cache for the latest job search run (replaced on search, removed on clear)."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

from pydantic import ValidationError

from tailrd.search.models import SearchRun

_SCHEMA = """
CREATE TABLE IF NOT EXISTS search_cache (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    payload TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
"""


class SearchCache:
    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        try:
            conn.executescript(_SCHEMA)
            yield conn
            conn.commit()
        finally:
            conn.close()

    def load(self) -> SearchRun | None:
        if not self.db_path.is_file():
            return None
        with self._connect() as conn:
            row = conn.execute("SELECT payload FROM search_cache WHERE id = 1").fetchone()
            if row is None:
                return None
            try:
                return SearchRun.model_validate_json(str(row["payload"]))
            except (ValueError, ValidationError):
                conn.execute("DELETE FROM search_cache")
                return None

    def save(self, run: SearchRun) -> None:
        payload = run.model_dump_json()
        now = datetime.now(UTC).isoformat()
        with self._connect() as conn:
            conn.execute("DELETE FROM search_cache")
            conn.execute(
                "INSERT INTO search_cache (id, payload, updated_at) VALUES (1, ?, ?)",
                (payload, now),
            )

    def clear(self) -> None:
        if not self.db_path.is_file():
            return
        with self._connect() as conn:
            conn.execute("DELETE FROM search_cache")
