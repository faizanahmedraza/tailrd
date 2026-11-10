"""Gap detection models."""

from __future__ import annotations

from typing import Literal

from tailrd.models.base import TailrdModel
from tailrd.models.jd import Requirement

GapReason = Literal["missing", "ambiguous", "level_unknown", "years_unknown", "metric_missing"]


class Question(TailrdModel):
    key: str  # stable key used by the answers log
    text: str
    kind: Literal["text", "yes_no", "level", "number"] = "text"


class Gap(TailrdModel):
    requirement: Requirement | None = None  # None for gaps not tied to one requirement (metrics)
    reason: GapReason
    question: Question
    required: bool = True  # False for nice-to-have requirements
