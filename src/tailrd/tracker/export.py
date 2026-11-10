"""CSV export of the tracker."""

from __future__ import annotations

import csv
import io

from tailrd.models.application import Application

COLUMNS = (
    "id",
    "company",
    "role",
    "job_id",
    "status",
    "applied_on",
    "follow_up_on",
    "notes",
    "created_at",
)


def _safe(value: object) -> str:
    """Stop spreadsheets from running a cell as a formula."""
    text = "" if value is None else str(value)
    return f"'{text}" if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


def to_csv(rows: list[Application]) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(COLUMNS)
    for a in rows:
        data = a.model_dump()
        writer.writerow([_safe(data[c]) for c in COLUMNS])
    return buffer.getvalue()
