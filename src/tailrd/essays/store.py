"""The answer sheet of one job: `answers.json` (the data) and `answers.md` (to read and copy from),
both inside the job's folder."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

from pydantic import Field, ValidationError

from tailrd.errors import ProfileValidationError
from tailrd.fsutil import ensure_inside, write_atomic
from tailrd.models.base import TailrdModel
from tailrd.models.documents import EmailKind, Lang

SHEET_JSON = "answers.json"
SHEET_MD = "answers.md"
MAX_ANSWER = 10_000
MAX_ANSWERS = 200
MAX_QUESTION = 2000


class SavedAnswer(TailrdModel):
    id: str
    question: str
    text: str
    limit: int | None = None
    lang: Lang = "en"
    profile: str = ""  # name of the profile it was written from
    notes: str = ""  # the user's own points for this answer
    warnings: list[str] = Field(default_factory=list)
    edited: bool = False
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime | None = None
    sent_text: str | None = None  # exactly what was submitted; later edits do not touch it
    sent_at: datetime | None = None
    email: EmailKind | None = None  # an email draft (question is its name), not a form answer
    recipient: str = ""  # name in the greeting of an email

    @property
    def length(self) -> int:
        return len(self.text)

    @property
    def over_limit(self) -> bool:
        return self.limit is not None and self.length > self.limit


class AnswerSheet(TailrdModel):
    version: int = 1
    company: str = ""
    role: str = ""
    application_id: int | None = None  # tracker entry it belonged to when last written
    answers: list[SavedAnswer] = Field(default_factory=list)


def render_markdown(sheet: AnswerSheet) -> str:
    title = " - ".join(p for p in (sheet.company, sheet.role) if p) or "Application"
    lines = [f"# Application answers: {title}", ""]
    if sheet.application_id is not None:
        lines += [f"Tracker application #{sheet.application_id}", ""]
    for n, a in enumerate(sheet.answers, start=1):
        limit = f"{a.length} / {a.limit} characters" if a.limit else f"{a.length} characters"
        lines += [f"## {n}. {a.question}", "", f"_{limit}, {a.lang.upper()}_", "", a.text, ""]
        if a.sent_text is not None:
            day = f" on {a.sent_at.astimezone():%Y-%m-%d}" if a.sent_at else ""
            same = a.sent_text == a.text
            lines += [f"_Sent{day}{' as above' if same else ':'}_", ""]
            lines += [] if same else [a.sent_text, ""]
    return "\n".join(lines).rstrip() + "\n"


class AnswerSheetStore:
    """Reads and writes the answer sheet of the job whose folder is `folder`."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.path = ensure_inside(folder, folder / SHEET_JSON)
        self.md_path = ensure_inside(folder, folder / SHEET_MD)

    def exists(self) -> bool:
        return self.path.is_file()

    def load(self) -> AnswerSheet:
        if not self.path.is_file():
            return AnswerSheet()
        try:
            return AnswerSheet.model_validate(json.loads(self.path.read_text(encoding="utf-8")))
        except (OSError, ValueError, ValidationError) as exc:
            raise ProfileValidationError(
                "The saved answers of this job could not be read.", detail=str(exc)[:500]
            ) from exc

    def save(self, sheet: AnswerSheet) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        write_atomic(self.path, (sheet.model_dump_json(indent=2) + "\n").encode("utf-8"))
        write_atomic(self.md_path, render_markdown(sheet).encode("utf-8"))

    def get(self, answer_id: str) -> SavedAnswer:
        for a in self.load().answers:
            if a.id == answer_id:
                return a
        raise ProfileValidationError("That answer does not exist (any more).")

    def add(
        self,
        answer: SavedAnswer,
        *,
        company: str,
        role: str,
        application_id: int | None = None,
    ) -> SavedAnswer:
        """Add an answer (its id is assigned here) and refresh the sheet's job details."""
        return self.add_many([answer], company=company, role=role, application_id=application_id)[0]

    def add_many(
        self,
        new_answers: list[SavedAnswer],
        *,
        company: str,
        role: str,
        application_id: int | None = None,
    ) -> list[SavedAnswer]:
        """Add one or more answers atomically in one save, assigning sequential ids."""
        sheet = self.load()
        if len(sheet.answers) + len(new_answers) > MAX_ANSWERS:
            raise ProfileValidationError(f"A job can keep at most {MAX_ANSWERS} answers.")
        numbers = [int(a.id[2:]) for a in sheet.answers if a.id[2:].isdigit()]
        next_num = max(numbers, default=0) + 1
        saved_list: list[SavedAnswer] = []
        for item in new_answers:
            saved_list.append(item.model_copy(update={"id": f"q-{next_num}"}))
            next_num += 1
        sheet = sheet.model_copy(
            update={
                "company": company or sheet.company,
                "role": role or sheet.role,
                "application_id": application_id
                if application_id is not None
                else sheet.application_id,
                "answers": [*sheet.answers, *saved_list],
            }
        )
        self.save(sheet)
        return saved_list

    def update_text(self, answer_id: str, text: str, *, now: datetime | None = None) -> SavedAnswer:
        """Keep the user's own edit of an answer."""
        text = text.replace("\r\n", "\n").strip()
        if not text:
            raise ProfileValidationError("The answer cannot be empty. Delete it instead.")
        if len(text) > MAX_ANSWER:
            raise ProfileValidationError(f"An answer can have at most {MAX_ANSWER} characters.")
        sheet = self.load()
        changed: SavedAnswer | None = None
        answers: list[SavedAnswer] = []
        for a in sheet.answers:
            if a.id == answer_id:
                if a.text != text:
                    a = a.model_copy(
                        update={
                            "text": text,
                            "edited": True,
                            "updated_at": now or datetime.now(UTC),
                        }
                    )
                changed = a
            answers.append(a)
        if changed is None:
            raise ProfileValidationError("That answer does not exist (any more).")
        self.save(sheet.model_copy(update={"answers": answers}))
        return changed

    def replace_many(
        self,
        replacements: dict[str, SavedAnswer],
        *,
        now: datetime | None = None,
    ) -> list[SavedAnswer]:
        """Replace one or more saved answers in place, keeping their ids, order, and creation time."""
        sheet = self.load()
        existing_ids = {a.id for a in sheet.answers}
        missing = [aid for aid in replacements if aid not in existing_ids]
        if missing:
            raise ProfileValidationError("That answer does not exist (any more).")
        stamp = now or datetime.now(UTC)
        updated_list: list[SavedAnswer] = []
        answers: list[SavedAnswer] = []
        for a in sheet.answers:
            fresh = replacements.get(a.id)
            if fresh is not None:
                a = fresh.model_copy(
                    update={
                        "id": a.id,
                        "edited": False,
                        "created_at": a.created_at,
                        "updated_at": stamp,
                        "sent_text": a.sent_text,
                        "sent_at": a.sent_at,
                    }
                )
                updated_list.append(a)
            answers.append(a)
        self.save(sheet.model_copy(update={"answers": answers}))
        return updated_list

    def record_sent(
        self,
        sent: list[tuple[str, str]],
        *,
        company: str,
        role: str,
        application_id: int | None = None,
        now: datetime | None = None,
    ) -> list[SavedAnswer]:
        """Keep (question, answer) pairs exactly as they were submitted. A question already on the
        sheet keeps its own text next to the sent one; others are added."""
        stamp = now or datetime.now(UTC)
        pairs = [(" ".join(q.split()), t.replace("\r\n", "\n").strip()) for q, t in sent]
        if not pairs or any(not q or not t for q, t in pairs):
            raise ProfileValidationError("Every sent answer needs its question and its text.")
        if any(len(q) > MAX_QUESTION or len(t) > MAX_ANSWER for q, t in pairs):
            raise ProfileValidationError(
                f"A question can have at most {MAX_QUESTION} characters and an answer {MAX_ANSWER}."
            )
        known = {a.question.casefold() for a in self.load().answers}
        fresh = {q.casefold(): (q, t) for q, t in pairs if q.casefold() not in known}
        if fresh:
            self.add_many(
                [SavedAnswer(id="", question=q, text=t) for q, t in fresh.values()],
                company=company, role=role, application_id=application_id,
            )  # fmt: skip
        sheet = self.load()
        ids = {a.question.casefold(): a.id for a in sheet.answers}  # asked twice: the newest one
        texts = {ids[q.casefold()]: t for q, t in pairs}
        answers = [
            a.model_copy(update={"sent_text": texts[a.id], "sent_at": stamp})
            if a.id in texts
            else a
            for a in sheet.answers
        ]
        self.save(sheet.model_copy(update={"answers": answers}))
        return [a for a in answers if a.id in texts]

    def delete(self, answer_id: str) -> bool:
        sheet = self.load()
        kept = [a for a in sheet.answers if a.id != answer_id]
        if len(kept) == len(sheet.answers):
            return False
        self.save(sheet.model_copy(update={"answers": kept}))
        return True
