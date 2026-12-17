"""Analysis report models."""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import Field, model_validator

from tailrd.models.base import TailrdModel


class AtsReport(TailrdModel):
    score: int = Field(ge=0, le=100)
    breakdown: dict[str, int]
    matched: list[str] = Field(default_factory=list)
    missing: list[str] = Field(default_factory=list)
    covered: list[str] = Field(default_factory=list)  # matched through the profile, not the CV text

    @model_validator(mode="after")
    def _breakdown_sums(self) -> AtsReport:
        if self.breakdown and sum(self.breakdown.values()) != self.score:
            raise ValueError("breakdown must add up to the score")
        return self


class NextStep(TailrdModel):
    text: str
    due: date | None = None
    done: bool = False


class StarHook(TailrdModel):
    question: str
    source_id: str  # profile item id the answer should be built on
    hint: str


class InterviewPrep(TailrdModel):
    technical_topics: list[str] = Field(default_factory=list)
    behavioral: list[StarHook] = Field(default_factory=list)
    company_research: list[str] = Field(default_factory=list)
    questions_to_ask: list[str] = Field(default_factory=list)
    gaps_to_address: list[str] = Field(default_factory=list)


class Analysis(TailrdModel):
    ats: AtsReport
    recommendation: Literal["Strong Yes", "Yes", "Maybe", "No"]
    reasons: list[str]
    keyword_match: Literal["Low", "Medium", "High"]  # CV against the posting text
    keyword_match_range: tuple[int, int]
    interview_chance: str  # from the user's own results, for example "about 1 in 90"
    interview_note: str
    next_steps: list[NextStep] = Field(default_factory=list)
    prep: InterviewPrep = Field(default_factory=InterviewPrep)
