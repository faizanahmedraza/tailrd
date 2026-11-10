"""Interview chance: a banded estimate, never a promise."""

from __future__ import annotations

from typing import Literal

from tailrd.scoring import constants as c
from tailrd.scoring.ats import AtsDetail

Chance = Literal["Low", "Medium", "High"]
DISCLAIMER = (
    "This is a rough estimate from keyword match, experience fit and known blockers. It cannot know "
    "the other applicants, the recruiter's priorities, or how the posting was written. Use it as guidance, "
    "not as a prediction."
)


def estimate_chance(detail: AtsDetail, blockers: list[str]) -> tuple[Chance, tuple[int, int], str]:
    r = detail.report
    p = (
        c.CHANCE_BASE
        + c.CHANCE_COVERAGE * detail.coverage
        + c.CHANCE_SCORE * (r.score / 100)
        + c.CHANCE_FIT * (r.breakdown["experience_fit"] / 20)
        - c.CHANCE_BLOCKER_PENALTY * len(blockers)
    )
    p = min(c.CHANCE_MAX, max(c.CHANCE_MIN, p))
    center = round(p * 100)
    low, high = max(1, center - c.CHANCE_HALF_WIDTH), min(95, center + c.CHANCE_HALF_WIDTH)
    label: Chance = (
        "Low" if center < c.LOW_BELOW else "Medium" if center < c.MEDIUM_BELOW else "High"
    )
    note = f"About {low} to {high} percent. {DISCLAIMER}"
    return label, (low, high), note
