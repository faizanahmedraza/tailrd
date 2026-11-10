"""Application tracker row."""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Literal

from pydantic import Field

from tailrd.models.base import TailrdModel

Status = Literal["draft", "applied", "interview", "offer", "rejected", "withdrawn"]


class Application(TailrdModel):
    id: int | None = None
    company: str
    role: str
    job_id: str
    jd_hash: str
    status: Status = "draft"
    applied_on: date | None = None
    follow_up_on: date | None = None
    notes: str = ""
    run_dir: str = ""
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
