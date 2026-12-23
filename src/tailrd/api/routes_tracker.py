"""Application tracker page."""

from __future__ import annotations

import re
import secrets
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import get_args
from urllib.parse import urlencode

from fastapi import APIRouter, File, Form, Query, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response

from tailrd.api.routes_jobs import get_session
from tailrd.api.routes_mail import drop_other_profiles_mail
from tailrd.api.routes_profile import error_page, redirect, render_page, set_flash
from tailrd.apply import collect_answers
from tailrd.errors import OutputPathError, ProfileValidationError, TailrdError
from tailrd.fsutil import ensure_inside
from tailrd.jd.drafts import DraftRecord, DraftStore
from tailrd.jd.extractor import extract_jd
from tailrd.jd.slug import role_key
from tailrd.models.application import Application, Status
from tailrd.output.mirror import resolve_run_dir
from tailrd.pipeline import assets_for, default_options, restore_run_from_folder
from tailrd.profile.answers import AnswersLog
from tailrd.profile.store import ProfileStore
from tailrd.tracker.compare import cv_lines, diff_lines
from tailrd.tracker.export import from_csv, to_csv
from tailrd.tracker.replies import by_cv_version, by_source
from tailrd.tracker.repo import FOLLOW_UP_DAYS, TrackerRepo
from tailrd.tracker.shared import check_may_apply

router = APIRouter()
MAX_IMPORT_BYTES = 2 * 1024 * 1024
STATUSES: tuple[str, ...] = get_args(Status)
TRACKER_MEDIA = {
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".md": "text/markdown; charset=utf-8",
}


def _repo(request: Request) -> TrackerRepo:
    return TrackerRepo(request.app.state.settings.data_dir / "tailrd.db")


def _app_files(output_dir: Path, link_dir: str, app: Application) -> list[str]:
    folder = resolve_run_dir(output_dir, link_dir, app.run_dir)
    if folder is None:
        return []
    return sorted(p.name for p in folder.iterdir() if p.is_file() and p.suffix in TRACKER_MEDIA)


PER_PAGE_CHOICES = (10, 25, 50)
COMPARE_CHOICES = 20  # most matches listed at once in "Compare two CVs"
# Columns that can be sorted; "added" is the order the applications were created in.
SORT_COLUMNS: dict[str, str] = {
    "added": "#",
    "company": "Company",
    "role": "Role",
    "status": "Status",
    "applied": "Applied",
    "follow_up": "Follow-up",
    "updated": "Updated",
}


def _utc(moment: datetime) -> datetime:
    """Comparable time: generated applications store local time without a zone, edits UTC."""
    return moment.astimezone(UTC)


def _sort_rows(rows: list[Application], sort: str, direction: str) -> list[Application]:
    reverse = direction == "desc"
    if sort == "added":
        return sorted(rows, key=lambda a: a.id or 0, reverse=reverse)
    if sort == "updated":
        return sorted(rows, key=lambda a: _utc(a.last_changed), reverse=reverse)
    if sort == "applied":
        dated = [a for a in rows if a.applied_on is not None or a.applied_at is not None]
        undated = [a for a in rows if a.applied_on is None and a.applied_at is None]
        return (
            sorted(
                dated,
                key=lambda a: (
                    a.applied_on or (a.applied_at.date() if a.applied_at else date.min),
                    _utc(a.applied_at) if a.applied_at else datetime.min.replace(tzinfo=UTC),
                ),
                reverse=reverse,
            )
            + undated
        )
    if sort == "follow_up":
        dated = [a for a in rows if a.follow_up_on is not None or a.follow_up_at is not None]
        undated = [a for a in rows if a.follow_up_on is None and a.follow_up_at is None]
        return (
            sorted(
                dated,
                key=lambda a: (
                    a.follow_up_on or (a.follow_up_at.date() if a.follow_up_at else date.min),
                    _utc(a.follow_up_at) if a.follow_up_at else datetime.min.replace(tzinfo=UTC),
                ),
                reverse=reverse,
            )
            + undated
        )
    return sorted(rows, key=lambda a: str(getattr(a, sort)).casefold(), reverse=reverse)


QUERY_LIMIT = 300
# "company:siemens" narrows a word to one field; the other spellings are what people type.
_FIELD_ALIASES: dict[str, str] = {
    "company": "company", "firma": "company", "role": "role", "title": "role", "job": "role",
    "ref": "ref", "reference": "ref", "id": "ref", "note": "note", "notes": "note",
    "status": "status",
}  # fmt: skip
_ENTRY_SPLIT = re.compile(r"[,;|\n]+")
# "#12" picks application 12 exactly, "#10-15" the numbers 10 to 15 (the # column).
_NUMBER = re.compile(r"#(\d{1,9})(?:-#?(\d{1,9}))?")


def parse_query(text: str) -> list[list[tuple[str, str]]]:
    """Search entries, split at commas (or ; and |): an application matches when it fits any
    entry, and fits an entry when it holds every (field, word) of it ("" field = anywhere).
    "Siemens, Bosch backend" -> [[("", "siemens")], [("", "bosch"), ("", "backend")]].
    "#12" and "#10-15" become ("#", "12-12") and ("#", "10-15"): an exact number range."""
    entries: list[list[tuple[str, str]]] = []
    for chunk in _ENTRY_SPLIT.split(text.casefold()):
        terms: list[tuple[str, str]] = []
        field = ""
        for word in chunk.split():
            if not word.strip("#"):  # a bare "#" is a number still being typed: no filter
                continue
            number = _NUMBER.fullmatch(word)
            if number:
                low, high = number.group(1), number.group(2) or number.group(1)
                terms.append(("#", f"{min(int(low), int(high))}-{max(int(low), int(high))}"))
                field = ""
                continue
            name, colon, rest = word.partition(":")
            if colon and name in _FIELD_ALIASES:
                field = _FIELD_ALIASES[name]
                word = rest
                if not word:  # "company: siemens" -> the field applies to the next word
                    continue
            terms.append((field, word))
            field = ""
        if terms and terms not in entries:
            entries.append(terms)
    return entries


def _back_to_panel(back: str) -> str:
    """Return to the same table view with the follow-up panel still open and in view, or to Home."""
    if back == "/":
        return back
    target = back if back.startswith("/tracker?") else "/tracker?fu=1"
    return target + "#follow-up"


def id_query(ids: list[int]) -> str:
    """Search text that lists exactly these applications: [3, 7, 8, 9] -> "#3, #7-9"."""
    runs: list[list[int]] = []
    for n in sorted(set(ids)):
        if runs and n == runs[-1][1] + 1:
            runs[-1][1] = n
        else:
            runs.append([n, n])
    text = ", ".join(f"#{lo}" if lo == hi else f"#{lo}-{hi}" for lo, hi in runs)
    return text if len(text) <= QUERY_LIMIT else ""


def _haystacks(app: Application) -> dict[str, str]:
    fields = {
        "company": app.company.casefold(),
        "role": app.role.casefold(),
        "ref": app.job_id.casefold(),
        "note": app.notes.casefold(),
        "status": app.status,
        "#": str(app.id or ""),
    }
    # A plain word looks at what names the application first ("main"); notes only as a fallback.
    fields["main"] = " ".join(
        (fields["company"], fields["role"], fields["ref"], app.status, str(app.id))
    )
    fields["all"] = f"{fields['main']} {fields['note']}"
    return fields


def _fits(hay: dict[str, str], terms: list[tuple[str, str]], anywhere: str) -> bool:
    for field, word in terms:
        if field == "#":
            low, _, high = word.partition("-")
            if not hay["#"] or not int(low) <= int(hay["#"]) <= int(high):
                return False
        elif word not in hay[field or anywhere]:
            return False
    return True


def search(apps: list[Application], entries: list[list[tuple[str, str]]]) -> list[Application]:
    """Applications that fit any entry, in their original order. A plain word matches company,
    role, reference or status; only an entry that finds nothing there also searches the notes,
    so "iceye, bmw" lists those companies, not every application whose note mentions BMW."""
    hays = [(a, _haystacks(a)) for a in apps]
    keep: set[int] = set()
    for terms in entries:
        hits = {i for i, (_, h) in enumerate(hays) if _fits(h, terms, "main")}
        if not hits:
            hits = {i for i, (_, h) in enumerate(hays) if _fits(h, terms, "all")}
        keep |= hits
    return [a for i, (a, _) in enumerate(hays) if i in keep]


@router.get("/tracker", response_class=HTMLResponse)
async def tracker_page(
    request: Request,
    status: str = "",
    q: str = "",
    page: int = 1,
    per_page: int = 10,
    sort: str = "added",
    order: str = Query("", alias="dir"),
    fu: str = "",
) -> Response:
    chosen: Status | None = status if status in STATUSES else None  # type: ignore[assignment]
    per_page = per_page if per_page in PER_PAGE_CHOICES else PER_PAGE_CHOICES[0]
    sort = sort if sort in SORT_COLUMNS else "added"
    newest_first = sort in ("added", "updated")
    direction = order if order in ("asc", "desc") else ("desc" if newest_first else "asc")
    flash, request.app.state.flash = request.app.state.flash, None
    repo = _repo(request)
    all_rows = repo.list_all()
    needle = q.strip()[:QUERY_LIMIT]
    entries = parse_query(needle)
    matching = [a for a in all_rows if chosen is None or a.status == chosen]
    if entries:
        matching = search(matching, entries)
    matching = _sort_rows(matching, sort, direction)
    pages = max(1, -(-len(matching) // per_page))
    page = min(max(page, 1), pages)
    rows = matching[(page - 1) * per_page : page * per_page]
    headers = {}
    for key, label in SORT_COLUMNS.items():
        active = sort == key
        link = {"status": chosen or "", "q": needle, "per_page": per_page, "sort": key}
        link["dir"] = "asc" if not active or direction == "desc" else "desc"
        state = ("ascending" if direction == "asc" else "descending") if active else "none"
        headers[key] = {"label": label, "url": "/tracker?" + urlencode(link), "state": state}
    s = request.app.state.settings
    files_by_id = {a.id: _app_files(s.output_dir, s.link_dir, a) for a in rows if a.id is not None}
    histories = repo.histories()
    counts = {s: sum(1 for a in all_rows if a.status == s) for s in STATUSES}
    due = repo.due(date.today(), now=datetime.now(UTC))
    due_ids = [a.id for a in due if a.id is not None]
    due_query = id_query(due_ids)
    drop_other_profiles_mail(request)
    ctx = {
        "rows": rows,
        "all_rows": all_rows,
        "can_compare": len(_compare_choices(all_rows)) > 1,
        "total": len(matching),
        "due": due,
        "due_ids": due_ids,
        "follow_up_open": fu == "1",
        "due_show_url": "/tracker?" + urlencode({"q": due_query, "per_page": per_page, "fu": 1})
        if due_query
        else "",
        "snooze_days": FOLLOW_UP_DAYS,
        "statuses": STATUSES,
        "chosen": chosen or "",
        "q": needle,
        "page": page,
        "pages": pages,
        "per_page": per_page,
        "per_page_choices": PER_PAGE_CHOICES,
        "sort": sort,
        "direction": direction,
        "headers": headers,
        "flash": flash,
        "files_by_id": files_by_id,
        "counts": counts,
        "histories": histories,
        "sources": sorted({a.source for a in all_rows if a.source}),
        "reply_tables": [
            ("Where you found the job", by_source(all_rows, histories)),
            ("CV version", by_cv_version(all_rows, histories)),
        ],
        "drafts": DraftStore(request.app.state.settings.data_dir / "drafts").list_open(all_rows),
        "draft_apps": [a for a in all_rows if a.status == "draft"],
        "mail_pending": len(request.app.state.mail_pending),
    }
    return render_page(request, "tracker.html", ctx)


@router.post("/tracker/{app_id}/resume")
def tracker_resume(request: Request, app_id: int) -> Response:
    """Reopen a tracked draft application at Fit report & PDFs (or Options if no PDFs exist)."""
    app = _repo(request).get(app_id)
    if app is None:
        return error_page(
            request, ProfileValidationError("That application does not exist."), "/tracker"
        )
    s = request.app.state.settings
    store = DraftStore(s.data_dir / "drafts")
    record = store.find_by_hash(app.jd_hash)
    if record is None:
        folder = resolve_run_dir(s.output_dir, s.link_dir, app.run_dir)
        try:
            if folder is None:
                raise OSError("missing run folder")
            text = (folder / "jd.txt").read_text(encoding="utf-8")
        except (OutputPathError, OSError):
            return error_page(
                request,
                ProfileValidationError(
                    "The saved job text of this application is gone, so it cannot be reopened. "
                    "Start it again from New job."
                ),
                "/tracker",
            )
        result = extract_jd(text, None)
        record = DraftRecord(
            id=secrets.token_urlsafe(8),
            source=result.source,
            result_jd=result.jd,
            jd=None if result.missing else result.jd,
            missing=result.missing,
            warnings=result.warnings,
            step="options" if not result.missing else "review",
            generated=True,
        )
        store.save(record)

    session = get_session(request, record.id)
    if session is not None and session.jd is not None:
        if session.run is not None:
            return redirect(f"/jobs/{record.id}/report")
        profile_store = ProfileStore(s.profile_dir)
        profile = profile_store.load()
        if profile is not None:
            inputs = collect_answers(AnswersLog(profile_store.answers_path), session.answers)
            restored = restore_run_from_folder(
                s,
                app,
                session.jd,
                profile,
                request.app.state.registry,
                answers=inputs.answer_keys,
                known_gaps=inputs.known_gaps,
            )
            if restored is not None:
                session.run = restored
                if session.options is None:
                    session.options = default_options(
                        profile,
                        session.jd,
                        request.app.state.registry,
                        assets_for(profile, profile_store),
                        date.today(),
                    )
                return redirect(f"/jobs/{record.id}/report")
    return redirect(f"/jobs/{record.id}/options" if record.jd else f"/jobs/{record.id}")


@router.get("/tracker/{app_id}/files/{filename}")
async def tracker_file(request: Request, app_id: int, filename: str) -> Response:
    app = _repo(request).get(app_id)
    if app is None or not app.run_dir or "/" in filename or "\\" in filename:
        return Response(status_code=404)
    s = request.app.state.settings
    folder = resolve_run_dir(s.output_dir, s.link_dir, app.run_dir)
    if folder is None:
        return Response(status_code=404)
    try:
        target = ensure_inside(folder, folder / filename)
    except OutputPathError:
        return Response(status_code=404)
    if not target.is_file() or target.suffix not in TRACKER_MEDIA:
        return Response(status_code=404)
    return FileResponse(
        target,
        media_type=TRACKER_MEDIA[target.suffix],
        headers={"Cache-Control": "no-store"},
    )


@router.get("/tracker/due.json")
async def tracker_due_json(request: Request) -> Response:
    """Return open applications whose follow-up reminder is due today."""
    today = date.today()
    due = _repo(request).due(today, now=datetime.now(UTC))
    return JSONResponse(
        {
            "today": today.isoformat(),
            "due": [
                {
                    "id": a.id,
                    "company": a.company,
                    "role": a.role,
                    "follow_up_on": a.follow_up_on.isoformat() if a.follow_up_on else None,
                }
                for a in due
            ],
        },
        headers={"Cache-Control": "no-store"},
    )


@router.get("/tracker/export.csv")
async def tracker_export(request: Request) -> Response:
    return Response(
        to_csv(_repo(request).list_all()),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="tailrd-applications.csv"'},
    )


@router.post("/tracker/import")
def tracker_import(request: Request, file: UploadFile | None = File(None)) -> Response:
    """Add the applications of a CSV exported earlier; ones already in the list are skipped."""
    try:
        if file is None or not file.filename:
            raise ProfileValidationError("Choose a CSV file.")
        data = file.file.read(MAX_IMPORT_BYTES + 1)
        if len(data) > MAX_IMPORT_BYTES:
            raise ProfileValidationError("This file is too large to be an applications list.")
        try:
            rows = from_csv(data.decode("utf-8-sig"))
        except UnicodeDecodeError as exc:
            raise ProfileValidationError("This is not a CSV text file.") from exc
    except TailrdError as exc:
        return error_page(request, exc, "/tracker")
    repo = _repo(request)
    # Same company and role is the same application; job references only tell two apart when
    # both are filled in and different.
    known: dict[tuple[str, str], set[str]] = {}
    for a in repo.list_all():
        known.setdefault((a.company.casefold(), role_key(a.role)), set()).add(a.job_id.casefold())
    added = skipped = 0
    for app in reversed(rows):  # the export lists the newest first; keep that order
        ids = known.setdefault((app.company.casefold(), role_key(app.role)), set())
        ref = app.job_id.casefold()
        if ids and (not ref or "" in ids or ref in ids):
            skipped += 1
            continue
        ids.add(ref)
        repo.add(app)
        added += 1
    note = f" {skipped} already in the list were skipped." if skipped else ""
    set_flash(request, f"Imported {added} application{'' if added == 1 else 's'}.{note}")
    return redirect("/tracker")


@router.post("/tracker/{app_id}/delete")
def tracker_delete(request: Request, app_id: int, back: str = Form("")) -> Response:
    """Remove the entry from the list; its files in the output folder stay."""
    repo = _repo(request)
    app = repo.get(app_id)
    if app is None:
        return error_page(
            request, ProfileValidationError("That application does not exist."), "/tracker"
        )
    repo.delete(app_id)
    DraftStore(request.app.state.settings.data_dir / "drafts").close_matching(
        text_hash=app.jd_hash, company=app.company, role=app.role
    )
    set_flash(
        request,
        f"Deleted: {app.company}, {app.role}. Its files in the output folder were kept.",
    )
    return redirect(back if back == "/" or back.startswith("/tracker?") else "/tracker")


def _compare_choices(apps: list[Application], q: str = "") -> list[dict[str, object]]:
    """The first applications with documents that match the search, for "Compare two CVs"."""
    found = [a for a in apps if a.run_dir]
    entries = parse_query(q.strip()[:QUERY_LIMIT])
    if entries:
        found = search(found, entries)
    return [
        {"id": a.id, "label": f"{a.company}, {a.role} (#{a.id})"} for a in found[:COMPARE_CHOICES]
    ]


@router.get("/tracker/compare/choices")
async def tracker_compare_choices(request: Request, q: str = "") -> Response:
    return JSONResponse(
        _compare_choices(_repo(request).list_all(), q), headers={"Cache-Control": "no-store"}
    )


@router.get("/tracker/compare", response_class=HTMLResponse)
async def tracker_compare(request: Request, a: int, b: int, lang: str = "") -> Response:
    repo = _repo(request)
    first, second = repo.get(a), repo.get(b)
    try:
        if first is None or second is None:
            raise ProfileValidationError("One of these applications does not exist.")
        s = request.app.state.settings
        lines = diff_lines(
            cv_lines(s.output_dir, first.run_dir, lang or None, link_dir=s.link_dir),
            cv_lines(s.output_dir, second.run_dir, lang or None, link_dir=s.link_dir),
        )
    except TailrdError as exc:
        return error_page(request, exc, "/tracker")
    ctx = {"first": first, "second": second, "lines": lines, "lang": lang}
    return render_page(request, "tracker_compare.html", ctx)


def _parse_follow_up(raw: str) -> tuple[date | None, datetime | None]:
    """Accept YYYY-MM-DDTHH:MM (datetime-local) or YYYY-MM-DD (plain date)."""
    text = raw.strip()
    if not text:
        return None, None
    if "T" in text or " " in text:
        dt = datetime.fromisoformat(text)
        if dt.tzinfo is None:
            dt = dt.astimezone()
        return dt.date(), dt
    return date.fromisoformat(text), None


def _snooze_target(app: Application) -> tuple[date, datetime | None]:
    later = date.today() + timedelta(days=FOLLOW_UP_DAYS)
    if app.follow_up_at is None:
        return later, None
    local_old = app.follow_up_at.astimezone()
    later_dt = datetime(
        later.year, later.month, later.day, local_old.hour, local_old.minute
    ).astimezone()
    return later, later_dt


@router.post("/tracker/follow-up/all")
async def tracker_follow_up_all(
    request: Request,
    action: str = Form(...),
    ids: list[int] = Form(default=[]),
    back: str = Form(""),
) -> Response:
    """Done or Snooze for every listed application that is still due (others are left alone)."""
    if action not in ("done", "snooze"):
        return error_page(request, ProfileValidationError("Unknown reminder action."), "/tracker")
    repo = _repo(request)
    wanted = set(ids)
    chosen = [a for a in repo.due(date.today(), now=datetime.now(UTC)) if a.id in wanted]
    later = date.today() + timedelta(days=FOLLOW_UP_DAYS) if action == "snooze" else None
    for a in chosen:
        if a.id is not None:
            if action == "snooze":
                snooze_day, snooze_at = _snooze_target(a)
                repo.set_follow_up(a.id, snooze_day, snooze_at)
            else:
                repo.set_follow_up(a.id, None, None)
    n = len(chosen)
    noun = "application" if n == 1 else "applications"
    if n == 0:
        set_flash(request, "Nothing to update: these reminders were already handled.")
    elif later is None:
        set_flash(request, f"Followed up on {n} {noun}. Their reminders are removed.")
    else:
        set_flash(request, f"Snoozed {n} {noun}. You will be reminded on {later.isoformat()}.")
    return redirect(_back_to_panel(back))


@router.post("/tracker/{app_id}/follow-up")
async def tracker_follow_up(
    request: Request,
    app_id: int,
    action: str = Form(...),
    back: str = Form(""),
) -> Response:
    """Done removes the reminder; Snooze moves it a week from today. The status stays."""
    if action not in ("done", "snooze"):
        return error_page(request, ProfileValidationError("Unknown reminder action."), "/tracker")
    repo = _repo(request)
    current = repo.get(app_id)
    if current is None:
        return error_page(
            request, ProfileValidationError("That application does not exist."), "/tracker"
        )
    if action == "snooze":
        later, later_at = _snooze_target(current)
        updated = repo.set_follow_up(app_id, later, later_at)
    else:
        later, later_at = None, None
        updated = repo.set_follow_up(app_id, None, None)
    if updated is None:
        return error_page(
            request, ProfileValidationError("That application does not exist."), "/tracker"
        )
    name = f"{updated.company}, {updated.role}"
    if later is None:
        set_flash(request, f"Followed up: {name}. Its reminder is removed.")
    else:
        when = later_at.strftime("%Y-%m-%d %H:%M") if later_at else later.isoformat()
        set_flash(request, f"Snoozed: {name}. You will be reminded on {when}.")
    return redirect(_back_to_panel(back))


@router.post("/tracker/{app_id}")
async def tracker_update(
    request: Request,
    app_id: int,
    status: str = Form(...),
    notes: str = Form(""),
    follow_up: str = Form(""),
    back: str = Form(""),
    details: str = Form(""),
    job_url: str = Form(""),
    source: str = Form(""),
    salary: str = Form(""),
    files_sent: str = Form(""),
) -> Response:
    try:
        follow_up_on, follow_up_at = _parse_follow_up(follow_up)
    except ValueError:
        return error_page(
            request,
            ProfileValidationError(
                "The reminder date and time must be valid (for example 2026-11-20 09:00)."
            ),
            "/tracker",
        )
    if status not in STATUSES:
        return error_page(
            request, ProfileValidationError("Choose one of the listed statuses."), "/tracker"
        )
    repo = _repo(request)
    current = repo.get(app_id)
    if current is not None:
        try:
            check_may_apply(request.app.state.settings, current, status)  # type: ignore[arg-type]
        except ProfileValidationError as exc:
            return error_page(request, exc, "/tracker")
    # An emptied "Remind me on" box removes an existing reminder. One that was empty already stays
    # unset so switching to "applied" or "interview" still plans the default 7-day follow-up.
    clear = (
        follow_up_on is None
        and follow_up_at is None
        and current is not None
        and (current.follow_up_on is not None or current.follow_up_at is not None)
    )
    if details:  # the form showed these boxes, so an empty one means "clear it"
        try:
            repo.set_details(
                app_id, job_url=job_url, source=source, salary=salary, files_sent=files_sent
            )
        except ProfileValidationError as exc:
            return error_page(request, exc, "/tracker")
    updated = repo.set_status(
        app_id,
        status,  # type: ignore[arg-type]
        date.today(),
        notes.strip()[:2000],
        follow_up_on,
        follow_up_at=follow_up_at,
        clear_follow_up=clear,
    )
    if updated is None:
        return error_page(
            request, ProfileValidationError("That application does not exist."), "/tracker"
        )
    if updated.status != "draft":
        DraftStore(request.app.state.settings.data_dir / "drafts").close_matching(
            text_hash=updated.jd_hash, company=updated.company, role=updated.role
        )
    set_flash(request, f"Saved: {updated.company}, {updated.role} is now {updated.status}.")
    return redirect(back if back.startswith("/tracker?") else "/tracker")
