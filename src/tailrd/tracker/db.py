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
        if "follow_up_at" not in columns:
            conn.execute("ALTER TABLE applications ADD COLUMN follow_up_at TEXT")
        if "updated_at" not in columns:
            # Existing rows were last changed no earlier than they were created.
            conn.execute("ALTER TABLE applications ADD COLUMN updated_at TEXT")
            conn.execute("UPDATE applications SET updated_at = created_at WHERE updated_at IS NULL")
        if "applied_at" not in columns:
            conn.execute("ALTER TABLE applications ADD COLUMN applied_at TEXT")
        conn.execute(
            "UPDATE applications SET applied_at = CASE"
            " WHEN substr(created_at, 1, 10) = applied_on THEN created_at"
            " WHEN substr(updated_at, 1, 10) = applied_on THEN updated_at"
            " ELSE applied_on || 'T00:00:00' END"
            " WHERE applied_on IS NOT NULL AND applied_at IS NULL"
        )
        yield conn
        conn.commit()
    finally:
        conn.close()
