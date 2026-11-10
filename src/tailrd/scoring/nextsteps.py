"""Next-steps checklist."""

from __future__ import annotations

from datetime import date, timedelta

from tailrd.models.analysis import NextStep
from tailrd.models.jd import JobDescription
from tailrd.scoring import constants as c
from tailrd.scoring.ats import AtsDetail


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
    if jd.contact_person:
        steps.append(
            NextStep(
                text=f"Send a short note to {jd.contact_person} after you apply (mention reference {jd.job_id})."
            )
        )
    else:
        steps.append(
            NextStep(
                text="Find the recruiter or hiring manager for this role on LinkedIn and send a short note after you apply."
            )
        )
    shown = ", ".join(r.matched[:4])
    steps.append(
        NextStep(
            text="Update your LinkedIn headline and skills so they match the job"
            + (f": {shown}." if shown else ".")
        )
    )
    missing_must = [t.label for t in detail.terms if t.weight == 2 and t.label in r.missing]
    if missing_must:
        steps.append(
            NextStep(
                text=f"Prepare a small piece of work that shows {missing_must[0]}, for example a short project or write-up."
            )
        )
    elif jd.responsibilities:
        steps.append(
            NextStep(
                text=f"Pick one project from your history that shows: {jd.responsibilities[0].rstrip('.')}."
            )
        )
    else:
        steps.append(
            NextStep(
                text="Pick one project from your history that best matches the job and keep a short write-up ready."
            )
        )
    steps.append(
        NextStep(
            text="Read the CV and the letter once, out loud. Change anything that does not sound like you."
        )
    )
    if blockers:
        steps.append(NextStep(text=f"Check this requirement before you apply: {blockers[0]}."))
    return steps[:6]
