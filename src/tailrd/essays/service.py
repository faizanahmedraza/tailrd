"""Write answers to open-ended application questions and keep them in the job's folder.

A job is either a tracked application (its folder is the one its documents were written to) or a
company and role typed in by the user (the folder Tailrd would use for that job). Nothing about
the answers is stored in the tracker database.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Literal
from urllib.parse import urlencode

from tailrd.config import Settings
from tailrd.errors import JdIncompleteError, OutputPathError, ProfileValidationError
from tailrd.essays.store import SHEET_JSON, AnswerSheetStore, SavedAnswer
from tailrd.fsutil import ensure_inside, write_atomic
from tailrd.generate.answer_writer import (
    MAX_BATCH_QUESTIONS,
    QuestionSpec,
    write_answer,
    write_answers_batch,
)
from tailrd.generate.email_writer import EMAIL_LABELS, sent_letter, write_email
from tailrd.jd.extractor import extract_jd, posting_text
from tailrd.jd.slug import make_job_id, role_key
from tailrd.llm.base import LlmClient
from tailrd.models.application import Application
from tailrd.models.documents import EmailKind
from tailrd.models.jd import JobDescription
from tailrd.models.profile import Profile
from tailrd.output.mirror import resolve_run_dir
from tailrd.output.writer import archive_dir
from tailrd.profile.registry import OUTPUT_SUB, ProfileRegistry
from tailrd.tracker.lookup import check_companies, is_submitted
from tailrd.tracker.repo import TrackerRepo

MAX_COMPANY = 120
MAX_ROLE = 160
MAX_MATCHES = 8
JD_FILE = "jd.txt"

MatchKind = Literal["same_job", "same_company", "similar_company"]
MATCH_LABELS: dict[str, str] = {
    "same_job": "Same company and role",
    "same_company": "Same company, other role",
    "similar_company": "Similar company name",
}


@dataclass(frozen=True)
class TrackerMatch:
    application: Application
    kind: MatchKind

    @property
    def label(self) -> str:
        return MATCH_LABELS[self.kind]


def find_tracker_matches(
    apps: list[Application], company: str, role: str = ""
) -> list[TrackerMatch]:
    """Tracked applications (any status) that may be the job the user is answering for: the same
    company and role first, then other roles at that company, then similar company names."""
    if not company.strip():
        return []
    check = check_companies(apps, [company])[0]
    wanted = role_key(role) if role.strip() else ""
    same_job = [a for a in check.applications if wanted and role_key(a.role) == wanted]
    others = [a for a in check.applications if a not in same_job]
    matches = [
        *(TrackerMatch(a, "same_job") for a in same_job),
        *(TrackerMatch(a, "same_company") for a in others),
        *(TrackerMatch(a, "similar_company") for a in check.similar),
    ]
    return matches[:MAX_MATCHES]


@dataclass
class AnswerTarget:
    """The job an answer is written for, and the folder its answers are kept in."""

    folder: Path
    company: str
    role: str
    jd: JobDescription
    application: Application | None = None
    job_text: str = ""  # typed or fetched for a job that is not tracked; kept as jd.txt
    ref: str = ""  # folder relative to the output folder, for links

    @property
    def query(self) -> str:
        """URL query that opens this job on the answers page."""
        if self.application is not None and self.application.id is not None:
            return urlencode({"app": self.application.id})
        return urlencode({"f": self.ref})

    @property
    def store(self) -> AnswerSheetStore:
        return AnswerSheetStore(self.folder)


def output_roots(settings: Settings) -> list[Path]:
    roots = [settings.effective_output_dir, settings.output_dir]
    unique: list[Path] = []
    for root in roots:
        if root.resolve() not in {r.resolve() for r in unique}:
            unique.append(root)
    return unique


def folder_ref(settings: Settings, folder: Path) -> str:
    """The folder relative to the output folder ("Acme-GmbH/Backend-Developer")."""
    for root in output_roots(settings):
        try:
            return folder.resolve().relative_to(root.resolve()).as_posix()
        except ValueError:
            continue
    return ""


def folder_from_ref(settings: Settings, ref: str) -> Path:
    """The job folder for a relative path from a link. Only folders inside the output folder."""
    parts = [p for p in ref.replace("\\", "/").split("/") if p]
    # Company and role, below _Profiles/<id> for a profile that keeps its own jobs.
    if not 1 <= len(parts) <= 5 or any(p in (".", "..") for p in parts):
        raise ProfileValidationError("That job folder was not found.")
    for root in output_roots(settings):
        try:
            folder = ensure_inside(root, root.joinpath(*parts))
        except OutputPathError:
            continue
        if folder.is_dir():
            return folder
    raise ProfileValidationError("That job folder was not found.")


def _clean(value: str, limit: int, what: str) -> str:
    value = " ".join(value.split())
    if len(value) > limit:
        raise ProfileValidationError(f"The {what} can have at most {limit} characters.")
    return value


def _minimal_jd(company: str, role: str) -> JobDescription:
    job_id, generated = make_job_id(None, company, role)
    return JobDescription(
        company=company, role_title=role, job_id=job_id, job_id_generated=generated
    )


_NUMBER_QUERY = re.compile(r"^#?(\d{1,9})$")


def search_tracker_applications(
    apps: list[Application], query: str, *, limit: int = 12
) -> list[Application]:
    """Search tracked applications (any status) by #number, number, company, role, ref, or status."""
    cleaned = query.strip()
    if not cleaned:
        return apps[:limit]
    m = _NUMBER_QUERY.fullmatch(cleaned)
    if m:
        wanted = int(m.group(1))
        exact = [a for a in apps if a.id == wanted]
        if exact:
            return exact
        token = m.group(1)
        return [a for a in apps if token in str(a.id or "") or token in a.job_id.casefold()][:limit]
    words = [
        w.lstrip("#") if w.startswith("#") and w[1:].isdigit() else w
        for w in cleaned.casefold().split()
    ]
    out: list[Application] = []
    for a in apps:
        hay = f"{a.id or ''} {a.company} {a.role} {a.job_id} {a.status} {a.notes}".casefold()
        if all(w in hay for w in words):
            out.append(a)
            if len(out) >= limit:
                break
    return out


def _jd_from_text(
    text: str, company: str, role: str, source_url: str | None = None
) -> JobDescription:
    """Read a posting with the built-in rules (no AI call); typed company and role win."""
    try:
        jd = extract_jd(text, None, source_url=source_url).jd
    except JdIncompleteError:
        return _minimal_jd(company, role).model_copy(
            update={"raw_text": posting_text(text), "source_url": source_url}
        )
    update: dict[str, object] = {}
    if company:
        update["company"] = company
    if role:
        update["role_title"] = role
    jd = jd.model_copy(update=update)
    if jd.job_id_generated:
        jd = jd.model_copy(update={"job_id": make_job_id(None, jd.company, jd.role_title)[0]})
    return jd


def _jd_from_folder(folder: Path, company: str, role: str) -> JobDescription:
    path = folder / JD_FILE
    try:
        text = path.read_text(encoding="utf-8") if path.is_file() else ""
    except OSError:
        text = ""
    return _jd_from_text(text, company, role) if text.strip() else _minimal_jd(company, role)


def application_for_folder(settings: Settings, folder: Path) -> Application | None:
    """The tracked application whose documents live in this folder, if any."""
    wanted = folder.resolve()
    apps = TrackerRepo(settings.data_dir / "tailrd.db").list_all()
    for app in apps:
        found = resolve_run_dir(settings.output_dir, settings.link_dir, app.run_dir)
        if found is not None and found.resolve() == wanted:
            return app
    store = AnswerSheetStore(folder)
    if store.exists():
        try:
            sheet = store.load()
        except ProfileValidationError:
            sheet = None
        if sheet is not None and sheet.application_id is not None:
            for app in apps:
                if app.id == sheet.application_id:
                    return app
    return None


def target_for_application(settings: Settings, app: Application) -> AnswerTarget:
    """A tracked application: its own folder, or the folder Tailrd would use when it has none
    (imported from CSV, or the files were moved)."""
    folder = resolve_run_dir(settings.output_dir, settings.link_dir, app.run_dir)
    if folder is None:
        job_id = "" if not app.job_id or app.job_id.startswith("ref-") else app.job_id
        folder = archive_dir(settings.profile_output_dir, app.company, app.role, job_id)
        ensure_inside(settings.effective_output_dir, folder)
    return AnswerTarget(
        folder=folder,
        company=app.company,
        role=app.role,
        jd=_jd_from_folder(folder, app.company, app.role),
        application=app,
        ref=folder_ref(settings, folder),
    )


def target_for_job(
    settings: Settings,
    company: str,
    role: str,
    job_text: str = "",
    source_url: str | None = None,
) -> AnswerTarget:
    """A job that is not tracked: kept in the folder Tailrd would write its documents to, so a
    later CV and letter for it land next to the answers."""
    company = _clean(company, MAX_COMPANY, "company name")
    role = _clean(role, MAX_ROLE, "role")
    if not company or not role:
        raise ProfileValidationError("Enter the company and the role you are applying for.")
    if job_text.strip():
        jd = _jd_from_text(job_text, company, role, source_url)
        job_id = "" if jd.job_id_generated else jd.job_id
    else:
        jd, job_id = None, ""
    folder = archive_dir(settings.profile_output_dir, company, role, job_id)
    ensure_inside(settings.effective_output_dir, folder)
    if jd is None:
        jd = _jd_from_folder(folder, company, role)
    return AnswerTarget(
        folder=folder,
        company=company,
        role=role,
        jd=jd,
        application=application_for_folder(settings, folder) if folder.is_dir() else None,
        job_text=posting_text(job_text),
        ref=folder_ref(settings, folder),
    )


def target_for_folder(settings: Settings, ref: str) -> AnswerTarget:
    folder = folder_from_ref(settings, ref)
    app = application_for_folder(settings, folder)
    if app is not None:
        return target_for_application(settings, app)
    sheet = AnswerSheetStore(folder).load()
    company, role = sheet.company, sheet.role
    if not (company and role) and (folder / JD_FILE).is_file():
        jd = _jd_from_folder(folder, company, role)
        company, role = company or jd.company, role or jd.role_title
    company = company or folder.parent.name.replace("-", " ")
    role = role or folder.name.replace("-", " ")
    return AnswerTarget(
        folder=folder,
        company=company,
        role=role,
        jd=_jd_from_folder(folder, company, role),
        ref=folder_ref(settings, folder),
    )


def write_and_save(
    target: AnswerTarget,
    profile: Profile,
    llm: LlmClient | None,
    question: str,
    limit: int | None,
    *,
    notes: str = "",
    answers: list[tuple[str, str]] | None = None,
    profile_name: str = "",
) -> SavedAnswer:
    """Write the answer (verified against the profile) and add it to the job's answer sheet."""
    result = write_answer(profile, target.jd, llm, question, limit, answers=answers, notes=notes)
    if target.job_text and not (target.folder / JD_FILE).exists():
        target.folder.mkdir(parents=True, exist_ok=True)
        write_atomic(target.folder / JD_FILE, target.job_text.encode("utf-8"))
    saved = SavedAnswer(
        id="",
        question=result.question,
        text=result.text,
        limit=result.limit,
        lang=result.lang,
        profile=profile_name,
        notes=notes.strip(),
        warnings=result.warnings,
    )
    app_id = target.application.id if target.application is not None else None
    return target.store.add(saved, company=target.company, role=target.role, application_id=app_id)


def write_batch_and_save(
    target: AnswerTarget,
    profile: Profile,
    llm: LlmClient | None,
    questions: list[QuestionSpec],
    *,
    answers: list[tuple[str, str]] | None = None,
    profile_name: str = "",
) -> list[SavedAnswer]:
    """Write answers to one or more questions in a single AI call and save them to the job folder."""
    results = write_answers_batch(profile, target.jd, llm, questions, answers=answers)
    if target.job_text and not (target.folder / JD_FILE).exists():
        target.folder.mkdir(parents=True, exist_ok=True)
        write_atomic(target.folder / JD_FILE, target.job_text.encode("utf-8"))
    to_save = [
        SavedAnswer(
            id="",
            question=res.question,
            text=res.text,
            limit=res.limit,
            lang=res.lang,
            profile=profile_name,
            notes=spec.notes.strip(),
            warnings=res.warnings,
        )
        for res, spec in zip(results, questions, strict=True)
    ]
    app_id = target.application.id if target.application is not None else None
    return target.store.add_many(
        to_save, company=target.company, role=target.role, application_id=app_id
    )


def _write_email(
    target: AnswerTarget,
    profile: Profile,
    llm: LlmClient | None,
    kind: EmailKind,
    recipient: str,
    notes: str,
    answers: list[tuple[str, str]] | None,
    profile_name: str,
) -> SavedAnswer:
    app = target.application
    if app is None:
        raise ProfileValidationError("Emails are written for an application in your tracker.")
    if kind == "follow_up" and not is_submitted(app):
        raise ProfileValidationError("This application was not sent yet, so do not follow up.")
    sent = app.applied_moment
    res = write_email(
        profile, target.jd, llm, kind,
        letter=sent_letter(target.folder, target.jd.language, profile),
        sent_on=sent.astimezone().date() if sent else None,
        recipient=recipient, notes=notes, answers=answers,
    )  # fmt: skip
    return SavedAnswer(
        id="", question=res.question, text=res.text, lang=res.lang, profile=profile_name,
        notes=notes.strip(), warnings=res.warnings, email=kind, recipient=recipient.strip(),
    )  # fmt: skip


def write_email_and_save(
    target: AnswerTarget,
    profile: Profile,
    llm: LlmClient | None,
    kind: EmailKind,
    *,
    recipient: str = "",
    notes: str = "",
    answers: list[tuple[str, str]] | None = None,
    profile_name: str = "",
) -> SavedAnswer:
    """Draft an email about a tracked application and keep it next to its form answers. Nothing
    is sent: the user reads it and sends it."""
    draft = _write_email(target, profile, llm, kind, recipient, notes, answers, profile_name)
    taken = {a.question for a in target.store.load().answers}
    label, n = EMAIL_LABELS[kind], 1
    while draft.question in taken:  # sent texts are kept by name, so each draft has its own
        n += 1
        draft = draft.model_copy(update={"question": f"{label} ({n})"})
    app_id = target.application.id if target.application is not None else None
    return target.store.add(draft, company=target.company, role=target.role, application_id=app_id)


def regenerate_answers(
    target: AnswerTarget,
    profile: Profile,
    llm: LlmClient | None,
    *,
    answer_id: str | None = None,
    limit: int | None = None,
    update_limit: bool = False,
    answers: list[tuple[str, str]] | None = None,
    profile_name: str = "",
) -> list[SavedAnswer]:
    """Regenerate one saved answer or email (by `answer_id`), or all form answers, in place.

    When `answer_id` is given and `update_limit` is True, `limit` replaces the saved character
    limit (or clears it to open-ended when None). Regenerating multiple answers batches up to
    `MAX_BATCH_QUESTIONS` per AI call so a full refresh uses the minimum number of API requests
    while keeping ids and order intact.
    """
    sheet = target.store.load()
    if answer_id is not None:
        chosen = [target.store.get(answer_id)]
    else:
        chosen = [a for a in sheet.answers if a.email is None]
        if not chosen:
            raise ProfileValidationError("There are no saved answers to regenerate.")
    replacements: dict[str, SavedAnswer] = {}
    if chosen[0].email is not None:
        item = chosen[0]
        fresh = _write_email(
            target, profile, llm, chosen[0].email, item.recipient, item.notes, answers, profile_name
        )
        replacements[item.id] = fresh.model_copy(update={"question": item.question})
    elif len(chosen) == 1:
        item = chosen[0]
        chosen_limit = limit if (answer_id is not None and update_limit) else item.limit
        res = write_answer(
            profile,
            target.jd,
            llm,
            item.question,
            chosen_limit,
            answers=answers,
            notes=item.notes,
        )
        replacements[item.id] = SavedAnswer(
            id=item.id,
            question=res.question,
            text=res.text,
            limit=res.limit,
            lang=res.lang,
            profile=profile_name,
            notes=item.notes,
            warnings=res.warnings,
        )
    else:
        for start in range(0, len(chosen), MAX_BATCH_QUESTIONS):
            chunk = chosen[start : start + MAX_BATCH_QUESTIONS]
            specs = [
                QuestionSpec(question=item.question, limit=item.limit, notes=item.notes)
                for item in chunk
            ]
            results = write_answers_batch(profile, target.jd, llm, specs, answers=answers)
            for item, res in zip(chunk, results, strict=True):
                replacements[item.id] = SavedAnswer(
                    id=item.id,
                    question=res.question,
                    text=res.text,
                    limit=res.limit,
                    lang=res.lang,
                    profile=profile_name,
                    notes=item.notes,
                    warnings=res.warnings,
                )
    return target.store.replace_many(replacements)


@dataclass
class SheetEntry:
    folder: Path
    ref: str
    company: str
    role: str
    count: int
    updated: datetime | None
    application: Application | None = None

    @property
    def query(self) -> str:
        if self.application is not None and self.application.id is not None:
            return urlencode({"app": self.application.id})
        return urlencode({"f": self.ref})


def list_sheets(settings: Settings) -> list[SheetEntry]:
    """Every job folder that holds saved answers, most recently changed first."""
    apps = TrackerRepo(settings.data_dir / "tailrd.db").list_all(every_profile=True)
    visible = ProfileRegistry(settings.data_dir).visible()
    by_folder: dict[Path, Application] = {}
    by_id: dict[int, Application] = {}
    for app in apps:
        if app.id is not None:
            by_id[app.id] = app
        found = resolve_run_dir(settings.output_dir, settings.link_dir, app.run_dir)
        if found is not None:
            by_folder.setdefault(found.resolve(), app)
    entries: list[SheetEntry] = []
    seen: set[Path] = set()
    for root in output_roots(settings):
        if not root.is_dir():
            continue
        own_folders = root.glob(f"{OUTPUT_SUB}/*/*/*/{SHEET_JSON}")
        for path in sorted([*root.glob(f"*/*/{SHEET_JSON}"), *own_folders]):
            folder = path.parent.resolve()
            if folder in seen:
                continue
            seen.add(folder)
            try:
                sheet = AnswerSheetStore(folder).load()
            except ProfileValidationError:
                continue
            if not sheet.answers:
                continue
            stamps = [a.updated_at or a.created_at for a in sheet.answers]
            matched_app = by_folder.get(folder) or (
                by_id.get(sheet.application_id) if sheet.application_id is not None else None
            )
            below = path.relative_to(root).parts
            folder_owner = below[1] if below[0] == OUTPUT_SUB else ""
            if not visible(matched_app.profile if matched_app else folder_owner):
                continue
            entries.append(
                SheetEntry(
                    folder=folder,
                    ref=folder_ref(settings, folder),
                    company=matched_app.company if matched_app else sheet.company,
                    role=matched_app.role if matched_app else sheet.role,
                    count=len(sheet.answers),
                    updated=max(stamps) if stamps else None,
                    application=matched_app,
                )
            )
    entries.sort(key=lambda e: e.updated.timestamp() if e.updated else 0.0, reverse=True)
    return entries
