"""Tracker queries."""

from __future__ import annotations

import sqlite3
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from tailrd.jd.slug import role_key
from tailrd.models.application import Application, Status
from tailrd.tracker.db import connect

FOLLOW_UP_DAYS = 7
OPEN_STATUSES = ("applied", "interview")


def _row(r: sqlite3.Row) -> Application:
    follow_up_at = datetime.fromisoformat(r["follow_up_at"]) if r["follow_up_at"] else None
    follow_up_on = (
        date.fromisoformat(r["follow_up_on"])
        if r["follow_up_on"]
        else (follow_up_at.date() if follow_up_at else None)
    )
    return Application(
        id=r["id"],
        company=r["company"],
        role=r["role"],
        job_id=r["job_id"],
        jd_hash=r["jd_hash"],
        status=r["status"],
        applied_on=date.fromisoformat(r["applied_on"]) if r["applied_on"] else None,
        applied_at=datetime.fromisoformat(r["applied_at"]) if r["applied_at"] else None,
        follow_up_on=follow_up_on,
        follow_up_at=follow_up_at,
        notes=r["notes"],
        run_dir=r["run_dir"],
        created_at=datetime.fromisoformat(r["created_at"]),
        updated_at=datetime.fromisoformat(r["updated_at"] or r["created_at"]),
    )


def _as_utc(moment: datetime) -> datetime:
    return moment.astimezone(UTC) if moment.tzinfo else moment.astimezone().astimezone(UTC)


def _default_follow_up_at(today: date) -> datetime | None:
    if today != date.today():
        return None
    return datetime.now().astimezone().replace(second=0, microsecond=0) + timedelta(
        days=FOLLOW_UP_DAYS
    )


class TrackerRepo:
    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path

    def add(self, app: Application) -> Application:
        follow_up_on = app.follow_up_on or (app.follow_up_at.date() if app.follow_up_at else None)
        with connect(self.db_path) as conn:
            cur = conn.execute(
                "INSERT INTO applications (company, role, job_id, jd_hash, status, applied_on,"
                " applied_at, notes, run_dir, created_at, follow_up_on, follow_up_at, updated_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    app.company,
                    app.role,
                    app.job_id,
                    app.jd_hash,
                    app.status,
                    app.applied_on.isoformat() if app.applied_on else None,
                    app.applied_at.isoformat() if app.applied_at else None,
                    app.notes,
                    app.run_dir,
                    app.created_at.isoformat(),
                    follow_up_on.isoformat() if follow_up_on else None,
                    app.follow_up_at.isoformat() if app.follow_up_at else None,
                    app.last_changed.isoformat(),
                ),
            )
            return app.model_copy(
                update={
                    "id": cur.lastrowid,
                    "follow_up_on": follow_up_on,
                    "updated_at": app.last_changed,
                }
            )

    def list_all(self, status: Status | None = None) -> list[Application]:
        query = "SELECT * FROM applications"
        params: tuple[str, ...] = ()
        if status:
            query, params = query + " WHERE status = ?", (status,)
        with connect(self.db_path) as conn:
            return [_row(r) for r in conn.execute(query + " ORDER BY id DESC", params)]

    def get(self, app_id: int) -> Application | None:
        with connect(self.db_path) as conn:
            r = conn.execute("SELECT * FROM applications WHERE id = ?", (app_id,)).fetchone()
        return _row(r) if r else None

    def delete(self, app_id: int) -> bool:
        with connect(self.db_path) as conn:
            return conn.execute("DELETE FROM applications WHERE id = ?", (app_id,)).rowcount > 0

    def update(
        self,
        app_id: int,
        *,
        status: Status | None = None,
        notes: str | None = None,
        applied_on: date | None = None,
        applied_at: datetime | None = None,
        follow_up_on: date | None = None,
        follow_up_at: datetime | None = None,
        run_dir: str | None = None,
        clear_follow_up: bool = False,
    ) -> None:
        """Change the given fields; None keeps a field as it is. clear_follow_up removes the
        reminder (follow_up_on / follow_up_at would set a new one)."""
        if follow_up_at is not None and follow_up_on is None:
            follow_up_on = follow_up_at.date()
        sets: list[str] = []
        values: list[object] = []
        if clear_follow_up and follow_up_on is None and follow_up_at is None:
            sets.append("follow_up_on = NULL")
            sets.append("follow_up_at = NULL")
        elif follow_up_on is not None and follow_up_at is None:
            # Replacing with a date-only reminder clears any older time component.
            sets.append("follow_up_at = NULL")
        for column, value in (
            ("status", status),
            ("notes", notes),
            ("applied_on", applied_on.isoformat() if applied_on else None),
            ("applied_at", applied_at.isoformat() if applied_at else None),
            ("follow_up_on", follow_up_on.isoformat() if follow_up_on else None),
            ("follow_up_at", follow_up_at.isoformat() if follow_up_at else None),
            ("run_dir", run_dir),
        ):
            if value is not None:
                sets.append(f"{column} = ?")
                values.append(value)
        if not sets:
            return
        sets.append("updated_at = ?")
        values.append(datetime.now(UTC).isoformat())
        with connect(self.db_path) as conn:
            conn.execute(
                f"UPDATE applications SET {', '.join(sets)} WHERE id = ?",  # noqa: S608 - columns are fixed
                (*values, app_id),
            )

    def set_status(
        self,
        app_id: int,
        status: Status,
        today: date,
        notes: str | None = None,
        follow_up_on: date | None = None,
        applied_at: datetime | None = None,
        *,
        follow_up_at: datetime | None = None,
        clear_follow_up: bool = False,
    ) -> Application | None:
        """Change the status. Moving to "applied" records the date/time once; changing status to
        "applied" or "interview" plans a default 7-day follow-up unless one was explicitly given
        or cleared."""
        current = self.get(app_id)
        if current is None:
            return None
        first_time = status == "applied" and current.applied_on is None
        applied_on = today if first_time else None
        chosen_applied_at: datetime | None = None
        if first_time:
            if applied_at is not None:
                chosen_applied_at = applied_at
            elif today == date.today():
                chosen_applied_at = datetime.now(UTC)
        chosen_follow_up_at = follow_up_at
        chosen_follow_up_on = follow_up_on or (follow_up_at.date() if follow_up_at else None)
        entering_open = status in OPEN_STATUSES and status != current.status
        if chosen_follow_up_on is None and entering_open and not clear_follow_up:
            chosen_follow_up_on = today + timedelta(days=FOLLOW_UP_DAYS)
            chosen_follow_up_at = _default_follow_up_at(today)
        self.update(
            app_id,
            status=status,
            notes=notes,
            applied_on=applied_on,
            applied_at=chosen_applied_at,
            follow_up_on=chosen_follow_up_on,
            follow_up_at=chosen_follow_up_at,
            clear_follow_up=clear_follow_up,
        )
        return self.get(app_id)

    def set_follow_up(
        self,
        app_id: int,
        follow_up_on: date | None,
        follow_up_at: datetime | None = None,
    ) -> Application | None:
        """Move the reminder to a date/time, or remove it with None. The status stays."""
        if self.get(app_id) is None:
            return None
        if follow_up_at is not None and follow_up_on is None:
            follow_up_on = follow_up_at.date()
        self.update(
            app_id,
            follow_up_on=follow_up_on,
            follow_up_at=follow_up_at,
            clear_follow_up=follow_up_on is None and follow_up_at is None,
        )
        return self.get(app_id)

    def due(self, today: date, now: datetime | None = None) -> list[Application]:
        """Open applications whose follow-up date (and time, when set) has come."""
        now_utc = _as_utc(now) if now is not None else None
        out: list[Application] = []
        for a in self.list_all():
            if a.status not in OPEN_STATUSES or a.follow_up_on is None:
                continue
            if a.follow_up_at is not None and now_utc is not None:
                if _as_utc(a.follow_up_at) <= now_utc:
                    out.append(a)
            elif a.follow_up_on <= today:
                out.append(a)
        return out

    def find_by_hash(self, jd_hash: str) -> list[Application]:
        with connect(self.db_path) as conn:
            rows = conn.execute(
                "SELECT * FROM applications WHERE jd_hash = ? ORDER BY id DESC", (jd_hash,)
            )
            return [_row(r) for r in rows]

    def find_by_company_role(self, company: str, role: str) -> list[Application]:
        with connect(self.db_path) as conn:
            rows = conn.execute(
                "SELECT * FROM applications WHERE lower(company) = lower(?) AND lower(role) = lower(?)"
                " ORDER BY id DESC",
                (company, role),
            )
            return [_row(r) for r in rows]

    def find_existing(
        self, company: str, role: str, job_id: str, jd_hash: str, *, job_id_is_real: bool
    ) -> Application | None:
        """The application for this very job: the same role at the company, with the same job text
        or the same real job reference. Another role at the same company is a new application."""
        key = role_key(role)
        for app in self.find_by_hash(jd_hash):
            if role_key(app.role) == key:
                return app
        if not job_id_is_real:
            return None
        with connect(self.db_path) as conn:
            rows = conn.execute(
                "SELECT * FROM applications WHERE lower(company) = lower(?) AND lower(job_id) = lower(?)"
                " ORDER BY id DESC",
                (company, job_id),
            ).fetchall()
        return next((a for a in map(_row, rows) if role_key(a.role) == key), None)
