"""Job drafts: a job that was read but not yet turned into documents survives a restart."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from pydantic import Field, ValidationError

from tailrd.fsutil import write_atomic
from tailrd.jd.dupes import jd_hash
from tailrd.jd.slug import role_key
from tailrd.models.base import TailrdModel
from tailrd.models.jd import JobDescription
from tailrd.models.profile import AnswerRecord

DRAFT_ID = re.compile(r"^[A-Za-z0-9_-]{6,40}$")


def _now() -> datetime:
    return datetime.now(UTC)


class DraftRecord(TailrdModel):
    id: str
    created_at: datetime = Field(default_factory=_now)
    updated_at: datetime = Field(default_factory=_now)
    source: Literal["llm", "rules"]
    result_jd: JobDescription  # as read from the posting
    jd: JobDescription | None = None  # set once company and title are known
    missing: list[Literal["company", "role_title"]] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    injection_flags: list[str] = Field(default_factory=list)
    answers: list[AnswerRecord] = Field(default_factory=list)
    step: Literal["review", "options"] = "review"
    generated: bool = False

    @property
    def shown(self) -> JobDescription:
        return self.jd or self.result_jd


class DraftStore:
    def __init__(self, directory: Path) -> None:
        self.directory = directory

    def _path(self, draft_id: str) -> Path | None:
        return self.directory / f"{draft_id}.json" if DRAFT_ID.fullmatch(draft_id) else None

    def save(self, record: DraftRecord) -> None:
        path = self._path(record.id)
        if path is None:
            return
        record.updated_at = _now()
        write_atomic(path, record.model_dump_json(indent=2).encode("utf-8"))

    def load(self, draft_id: str) -> DraftRecord | None:
        path = self._path(draft_id)
        if path is None or not path.is_file():
            return None
        try:
            return DraftRecord.model_validate_json(path.read_text(encoding="utf-8"))
        except (OSError, ValidationError):
            return None

    def list_open(self) -> list[DraftRecord]:
        """Drafts that have not produced documents yet, newest first."""
        return [r for r in self.list_all() if not r.generated]

    def list_all(self) -> list[DraftRecord]:
        if not self.directory.is_dir():
            return []
        records = (self.load(p.stem) for p in self.directory.glob("*.json"))
        return sorted(
            (r for r in records if r is not None), key=lambda r: r.updated_at, reverse=True
        )

    def find_same(self, jd: JobDescription) -> DraftRecord | None:
        """The draft for this very job: same text, same link, or same company and real job reference."""
        text = jd_hash(jd.raw_text)
        role = role_key(jd.role_title)
        for r in self.list_all():
            other = r.shown
            if jd_hash(other.raw_text) == text:
                return r
            # A reference or link can be shared by several roles of one company.
            if role not in {role_key(other.role_title), role_key(r.result_jd.role_title)}:
                continue
            if jd.source_url and other.source_url == jd.source_url:
                return r
            if (
                not jd.job_id_generated
                and not other.job_id_generated
                and jd.job_id.casefold() == other.job_id.casefold()
                and jd.company.casefold() == other.company.casefold()
            ):
                return r
        return None

    def delete(self, draft_id: str) -> None:
        path = self._path(draft_id)
        if path is not None:
            path.unlink(missing_ok=True)
