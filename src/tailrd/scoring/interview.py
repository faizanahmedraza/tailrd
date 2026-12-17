"""Two different numbers: how well the CV matches the posting, and how often the user's own
applications really led to an interview."""

from __future__ import annotations

from typing import Literal

from tailrd.scoring import constants as c
from tailrd.scoring.ats import AtsDetail
from tailrd.tracker.replies import SETTLED_DAYS, PastResults

MatchLabel = Literal["Low", "Medium", "High"]
DISCLAIMER = (
    "Keyword match is an estimate from the words, the experience level and the known blockers of "
    "this posting. It says how well your CV fits the text, not how likely an interview is."
)


def keyword_match(detail: AtsDetail, blockers: list[str]) -> tuple[MatchLabel, tuple[int, int]]:
    r = detail.report
    p = (
        c.MATCH_BASE
        + c.MATCH_COVERAGE * detail.coverage
        + c.MATCH_SCORE * (r.score / 100)
        + c.MATCH_FIT * (r.breakdown["experience_fit"] / 20)
        - c.MATCH_BLOCKER_PENALTY * len(blockers)
    )
    p = min(c.MATCH_MAX, max(c.MATCH_MIN, p))
    center = round(p * 100)
    low, high = max(1, center - c.MATCH_HALF_WIDTH), min(95, center + c.MATCH_HALF_WIDTH)
    label: MatchLabel = (
        "Low" if center < c.LOW_BELOW else "Medium" if center < c.MEDIUM_BELOW else "High"
    )
    return label, (low, high)


def interview_chance(past: PastResults) -> tuple[str, str]:
    """The chance in a few words, and what it is based on."""
    if past.sent < c.MIN_RESULTS:
        return "not enough results yet", (
            f"Tailrd works this out from your own applications and needs {c.MIN_RESULTS} finished "
            f"ones; your tracker has {past.sent}."
        )
    jobs = "similar jobs" if past.similar else "jobs (all kinds)"
    if past.interviews:
        chance = f"about 1 in {round(past.sent / past.interviews)}"
    else:
        chance = f"no interview yet in {past.sent} {jobs}"
    note = (
        f"From your tracker: {past.interviews} of {past.sent} {jobs} led to an interview. Counted "
        f"are jobs that were answered or sent more than {SETTLED_DAYS} days ago. Interviews that a "
        "rejection replaced before Tailrd kept a status history are missing, so the real number "
        "can be higher."
    )
    if past.interviews < c.FEW_INTERVIEWS:
        note += " With so few interviews, take it as a rough guide."
    return chance, note
