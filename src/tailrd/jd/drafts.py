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
from tailrd.models.application import Application
from tailrd.models.base import TailrdModel
from tailrd.models.jd import JobDescription
from tailrd.models.profile import AnswerRecord
from tailrd.profile.registry import ProfileRegistry
from tailrd.tracker.lookup import company_key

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
    profile: str = ""  # the profile it was started with; empty in older drafts

    @property
    def shown(self) -> JobDescription:
        return self.jd or self.result_jd


class DraftStore:
    def __init__(self, directory: Path) -> None:
        self.directory = directory
        self.profiles = ProfileRegistry(directory.parent)

    def _path(self, draft_id: str) -> Path | None:
        return self.directory / f"{draft_id}.json" if DRAFT_ID.fullmatch(draft_id) else None

    def save(self, record: DraftRecord) -> None:
        path = self._path(record.id)
        if path is None:
            return
        if not record.profile and not path.exists():
            record.profile = self.profiles.active_id
        record.updated_at = _now()
        write_atomic(path, record.model_dump_json(indent=2).encode("utf-8"))

    def load(self, draft_id: str) -> DraftRecord | None:
        path = self._path(draft_id)
        if path is None or not path.is_file():
            return None
        try:
            record = DraftRecord.model_validate_json(path.read_text(encoding="utf-8"))
        except (OSError, ValidationError):
            return None
        # a session fixed to one profile cannot open the others' jobs, not even by id
        foreign = self.profiles.pinned and not self.profiles.visible()(record.profile)
        return None if foreign else record

    def list_open(self, tracked: list[Application] | None = None) -> list[DraftRecord]:
        """Drafts that have not produced documents yet, newest first.

        When `tracked` is supplied, drafts whose job is already in the tracker (same posting hash
        or same company and role) are left out so finished or resumed applications do not linger
        as stale open drafts."""
        open_records = [r for r in self.list_all() if not r.generated]
        if not tracked:
            return open_records
        tracked_hashes = {a.jd_hash for a in tracked if a.jd_hash}
        tracked_jobs = {
            (company_key(a.company), role_key(a.role))
            for a in tracked
            if company_key(a.company) and role_key(a.role)
        }
        kept: list[DraftRecord] = []
        for r in open_records:
            shown = r.shown
            if shown.raw_text and jd_hash(shown.raw_text) in tracked_hashes:
                continue
            comp = company_key(shown.company)
            role = role_key(shown.role_title)
            if comp and role and (comp, role) in tracked_jobs:
                continue
            kept.append(r)
        return kept

    def close_matching(
        self,
        jd: JobDescription | None = None,
        *,
        text_hash: str = "",
        company: str = "",
        role: str = "",
    ) -> int:
        """Mark any open draft for this job as generated so it leaves the open drafts list."""
        want_hash = text_hash or (jd_hash(jd.raw_text) if jd and jd.raw_text else "")
        want_comp = company_key(company or (jd.company if jd else ""))
        want_role = role_key(role or (jd.role_title if jd else ""))
        closed = 0
        for r in self.list_all():
            if r.generated:
                continue
            shown = r.shown
            same_hash = bool(want_hash and shown.raw_text and jd_hash(shown.raw_text) == want_hash)
            same_job = bool(
                want_comp
                and want_role
                and company_key(shown.company) == want_comp
                and role_key(shown.role_title) == want_role
            )
            if same_hash or same_job:
                r.generated = True
                self.save(r)
                closed += 1
        return closed

    def list_all(self) -> list[DraftRecord]:
        if not self.directory.is_dir():
            return []
        records = (self.load(p.stem) for p in self.directory.glob("*.json"))
        visible = self.profiles.visible()
        return sorted(
            (r for r in records if r is not None and visible(r.profile)),
            key=lambda r: r.updated_at,
            reverse=True,
        )

    def find_by_hash(self, text_hash: str) -> DraftRecord | None:
        """The newest draft of the posting with this text hash."""
        return next((r for r in self.list_all() if jd_hash(r.shown.raw_text) == text_hash), None)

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
