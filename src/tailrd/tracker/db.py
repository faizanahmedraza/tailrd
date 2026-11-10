"""Application tracker storage (SQLite)."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS applications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    company TEXT NOT NULL,
    role TEXT NOT NULL,
    job_id TEXT NOT NULL,
    jd_hash TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'draft',
    applied_on TEXT,
    notes TEXT NOT NULL DEFAULT '',
    run_dir TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_applications_hash ON applications(jd_hash);
"""


@contextmanager
def connect(path: Path) -> Iterator[sqlite3.Connection]:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    try:
        conn.executescript(SCHEMA)
        columns = {row["name"] for row in conn.execute("PRAGMA table_info(applications)")}
        if "follow_up_on" not in columns:
            conn.execute("ALTER TABLE applications ADD COLUMN follow_up_on TEXT")
        yield conn
        conn.commit()
    finally:
        conn.close()
