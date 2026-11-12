"""Next-steps checklist: only what this job actually needs."""

from __future__ import annotations

from datetime import date, timedelta

from tailrd.models.analysis import NextStep
from tailrd.models.jd import JobDescription
from tailrd.scoring import constants as c
from tailrd.scoring.ats import AtsDetail

MAX_STEPS = 6


def next_steps(
    jd: JobDescription, detail: AtsDetail, blockers: list[str], today: date
) -> list[NextStep]:
    r = detail.report
    steps = [
        NextStep(
            text=f"Apply for {jd.role_title} at {jd.company}.",
            due=today + timedelta(days=c.APPLY_WITHIN_DAYS),
        )
    ]
    steps += [
        NextStep(text=f"Check this requirement before you apply: {b.rstrip('.')}.")
        for b in blockers[:2]
    ]
    missing_must = [t.label for t in detail.terms if t.weight == 2 and t.label in r.missing]
    steps += [
        NextStep(
            text=f"Prepare an honest answer on {label}: name what comes closest in your own work."
        )
        for label in missing_must[:2]
    ]
    steps.append(
        NextStep(text="Read the CV and the letter once and fix anything that is not true.")
    )
    return steps[:MAX_STEPS]
