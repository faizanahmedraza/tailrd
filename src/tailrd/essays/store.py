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
from tailrd.models.documents import Lang

SHEET_JSON = "answers.json"
SHEET_MD = "answers.md"
MAX_ANSWER = 10_000
MAX_ANSWERS = 200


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
                    }
                )
                updated_list.append(a)
            answers.append(a)
        self.save(sheet.model_copy(update={"answers": answers}))
        return updated_list

    def delete(self, answer_id: str) -> bool:
        sheet = self.load()
        kept = [a for a in sheet.answers if a.id != answer_id]
        if len(kept) == len(sheet.answers):
            return False
        self.save(sheet.model_copy(update={"answers": kept}))
        return True
