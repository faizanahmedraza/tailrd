"""Application tracker row."""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Literal

from pydantic import Field

from tailrd.models.base import TailrdModel

Status = Literal["draft", "applied", "interview", "offer", "rejected", "withdrawn"]


class StatusStep(TailrdModel):
    """One entry of an application's status history."""

    status: Status
    at: datetime | None = None  # None: from before the history was kept, date not known


class Application(TailrdModel):
    id: int | None = None
    company: str
    role: str
    job_id: str
    jd_hash: str
    status: Status = "draft"
    applied_on: date | None = None
    applied_at: datetime | None = None
    follow_up_on: date | None = None
    follow_up_at: datetime | None = None
    notes: str = ""
    run_dir: str = ""
    job_url: str = ""  # link to the posting
    source: str = ""  # where the job was found (board, company site, referral)
    salary: str = ""  # salary given in the application; never sent to an AI
    files_sent: str = ""  # names of the files uploaded, comma separated
    cv_version: str = ""  # layout, language and length of the CV, set by the run
    profile: str = ""  # id of the profile it was made with; empty: before this was noted
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    # Last change of any field (status, notes, dates, files); set by TrackerRepo on every write.
    updated_at: datetime | None = None

    @property
    def last_changed(self) -> datetime:
        return self.updated_at or self.created_at

    @property
    def applied_moment(self) -> datetime | None:
        if self.applied_at is not None:
            return self.applied_at
        if self.applied_on is not None:
            return datetime(self.applied_on.year, self.applied_on.month, self.applied_on.day)
        return None

    @property
    def follow_up_moment(self) -> datetime | None:
        if self.follow_up_at is not None:
            return self.follow_up_at
        if self.follow_up_on is not None:
            return datetime(self.follow_up_on.year, self.follow_up_on.month, self.follow_up_on.day)
        return None
