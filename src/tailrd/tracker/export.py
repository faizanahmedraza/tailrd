"""CSV export and import of the tracker."""

from __future__ import annotations

import csv
import io
from datetime import UTC, date, datetime
from typing import get_args

from tailrd.errors import ProfileValidationError
from tailrd.models.application import Application, Status
from tailrd.tracker.repo import MAX_DETAIL, clean_link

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
    "updated_at",
    "job_url",
    "source",
    "salary",
    "files_sent",
    "cv_version",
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
        data["updated_at"] = a.last_changed
        writer.writerow([_safe(data[c]) for c in COLUMNS])
    return buffer.getvalue()


MAX_IMPORT_ROWS = 2000
_STATUSES: tuple[str, ...] = get_args(Status)
# Common words from people's own lists, matched as the whole cell.
_STATUS_WORDS: dict[str, Status] = {
    "sent": "applied",
    "submitted": "applied",
    "beworben": "applied",
    "gesendet": "applied",
    "abgeschickt": "applied",
    "eingereicht": "applied",
    "vorstellungsgespräch": "interview",
    "angebot": "offer",
    "zusage": "offer",
    "abgelehnt": "rejected",
    "absage": "rejected",
    "zurückgezogen": "withdrawn",
}


def _unsafe(value: str) -> str:
    """Undo the formula guard that to_csv adds."""
    text = value.strip()
    return text[1:] if text[:1] == "'" and text[1:2] in ("=", "+", "-", "@", "\t", "\r") else text


def _day(value: str) -> date | None:
    try:
        return date.fromisoformat(value.strip()[:10]) if value.strip() else None
    except ValueError:
        return None


def _link(value: str) -> str:
    try:
        return clean_link(value)
    except ProfileValidationError:
        return ""


def from_csv(text: str) -> list[Application]:
    """Applications from a CSV with at least the columns company and role (as written by to_csv).

    Rows without a company or role are left out; an unknown status becomes draft, a bad date is empty."""
    reader = csv.DictReader(io.StringIO(text.lstrip("\ufeff")))
    names = {(n or "").strip().casefold() for n in reader.fieldnames or []}
    if not {"company", "role"} <= names:
        raise ProfileValidationError(
            "This file is not a Tailrd applications list. It needs the columns company and role."
        )
    rows: list[Application] = []
    for n, raw in enumerate(reader):
        if n >= MAX_IMPORT_ROWS:
            break
        row = {(k or "").strip().casefold(): _unsafe(v or "") for k, v in raw.items() if k}
        if not row.get("company") or not row.get("role"):
            continue
        status = row.get("status", "").casefold()
        status = _STATUS_WORDS.get(status, status)
        created = row.get("created_at", "")
        try:
            made = datetime.fromisoformat(created) if created else datetime.now(UTC)
        except ValueError:
            made = datetime.now(UTC)
        changed = row.get("updated_at", "")
        try:
            touched = datetime.fromisoformat(changed) if changed else made
        except ValueError:
            touched = made
        rows.append(
            Application(
                company=row["company"][:200],
                role=row["role"][:200],
                job_id=row.get("job_id", "")[:60],
                jd_hash="",
                status=status if status in _STATUSES else "draft",
                applied_on=_day(row.get("applied_on", "")),
                follow_up_on=_day(row.get("follow_up_on", "")),
                notes=row.get("notes", "")[:2000],
                created_at=made,
                updated_at=touched,
                job_url=_link(row.get("job_url", "")),
                source=row.get("source", "")[:MAX_DETAIL],
                salary=row.get("salary", "")[:MAX_DETAIL],
                files_sent=row.get("files_sent", "")[:MAX_DETAIL],
                cv_version=row.get("cv_version", "")[:MAX_DETAIL],
            )
        )
    return rows
