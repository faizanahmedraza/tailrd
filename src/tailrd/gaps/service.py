"""Record the user's answers to a question batch."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from tailrd.jd.drafts import DraftRecord, DraftStore
from tailrd.models.gaps import Gap
from tailrd.models.profile import AnswerRecord
from tailrd.profile.answers import AnswersLog, merge_into_profile
from tailrd.profile.store import ProfileStore


@dataclass(frozen=True)
class AnswerChoice:
    key: str
    answer: str = ""
    skip: bool = False
    save: bool = False  # user consents to keep it in the profile for future jobs


def _target(key: str) -> str | None:
    """Where a saved answer can be merged into the structured profile."""
    if key == "permit:work_authorization":
        return "extras.work_authorization"
    if key.startswith("language:"):
        return key
    return None


def record_answers(
    log: AnswersLog,
    store: ProfileStore,
    gaps: list[Gap],
    choices: Iterable[AnswerChoice],
    job_ref: str | None = None,
) -> list[AnswerRecord]:
    """Log every choice. An empty answer or Skip is stored as a known gap. Nothing goes into the
    profile unless the user ticked 'save'."""
    by_key = {g.question.key: g for g in gaps}
    records: list[AnswerRecord] = []
    for choice in choices:
        gap = by_key.get(choice.key)
        if gap is None:
            continue
        answer = choice.answer.strip()
        skipped = choice.skip or not answer
        save = choice.save and not skipped
        rec = log.record(
            choice.key,
            gap.question.text,
            None if skipped else answer,
            status="skipped" if skipped else "answered",
            save_to_profile=save,
            applies_to=_target(choice.key) if save else None,
            job_ref=job_ref,
        )
        records.append(rec)
        if save and rec.applies_to:
            profile = store.load()
            if profile is not None:
                store.save(merge_into_profile(profile, rec))
    return records


def record_for_draft(
    drafts: DraftStore,
    store: ProfileStore,
    record: DraftRecord,
    gaps: list[Gap],
    choices: Iterable[AnswerChoice],
) -> list[AnswerRecord]:
    """Record answers for a drafted job and move the draft on to the options step."""
    jd = record.jd
    records = record_answers(
        AnswersLog(store.answers_path), store, gaps, choices, job_ref=jd.job_id if jd else None
    )
    record.answers = [*record.answers, *records]
    record.step = "options"
    drafts.save(record)
    return records
