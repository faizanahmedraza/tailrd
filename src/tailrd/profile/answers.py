"""Answers log: follow-up answers and skipped questions, reused for future jobs."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from pydantic import TypeAdapter, ValidationError

from tailrd.errors import ProfileValidationError
from tailrd.fsutil import write_atomic
from tailrd.lang.names import LANG_ALIASES
from tailrd.models.profile import AnswerRecord, Profile
from tailrd.profile.edit import add_item, set_value

_ADAPTER = TypeAdapter(list[AnswerRecord])
_LIST_TARGETS = {"skills": "name", "interests": None}


class AnswersLog:
    def __init__(self, path: Path) -> None:
        self.path = path

    def load(self) -> list[AnswerRecord]:
        if not self.path.is_file():
            return []
        try:
            return _ADAPTER.validate_python(json.loads(self.path.read_text(encoding="utf-8")))
        except (ValueError, ValidationError) as exc:
            raise ProfileValidationError(
                "Your answers file could not be read.", detail=str(exc)[:500]
            ) from exc

    def _save(self, records: list[AnswerRecord]) -> None:
        payload = _ADAPTER.dump_json(records, indent=2)
        write_atomic(self.path, payload + b"\n")

    def record(
        self,
        question_key: str,
        question: str,
        answer: str | None,
        *,
        status: Literal["answered", "skipped"] = "answered",
        save_to_profile: bool = False,
        applies_to: str | None = None,
        job_ref: str | None = None,
        now: datetime | None = None,
    ) -> AnswerRecord:
        if status == "answered" and not (answer and answer.strip()):
            raise ProfileValidationError("An answered question needs an answer. Use skip instead.")
        records = self.load()
        rec = AnswerRecord(
            id=f"ans-{len(records) + 1}",
            question_key=question_key,
            question=question,
            answer=answer.strip() if answer else None,
            status=status,
            save_to_profile=save_to_profile,
            applies_to=applies_to,
            job_ref=job_ref,
            created_at=now or datetime.now(UTC),
        )
        self._save([*records, rec])
        return rec

    def forget(self, question_keys: set[str]) -> None:
        """Delete every record of these questions, so that no older answer comes back."""
        self._save([r for r in self.load() if r.question_key not in question_keys])

    def latest(self, question_key: str) -> AnswerRecord | None:
        matches = [r for r in self.load() if r.question_key == question_key]
        return matches[-1] if matches else None

    def answered(self, *, only_saved: bool = False) -> dict[str, str]:
        """Latest answer per key, excluding keys whose latest record is a skip.

        With only_saved, answers the user did not agree to keep are left out."""
        latest: dict[str, AnswerRecord] = {}
        for r in self.load():
            latest[r.question_key] = r
        return {
            k: r.answer or ""
            for k, r in latest.items()
            if r.status == "answered" and (r.save_to_profile or not only_saved)
        }

    def answered_records(self, *, only_saved: bool = False) -> list[AnswerRecord]:
        """Latest answered record per question key, in the order they were first asked."""
        latest: dict[str, AnswerRecord] = {}
        for r in self.load():
            latest[r.question_key] = r
        return [
            r
            for r in latest.values()
            if r.status == "answered" and (r.save_to_profile or not only_saved)
        ]

    def known_gaps(self) -> set[str]:
        latest: dict[str, AnswerRecord] = {}
        for r in self.load():
            latest[r.question_key] = r
        return {k for k, r in latest.items() if r.status == "skipped"}


def _merge_language(profile: Profile, key: str, level: str) -> Profile:
    aliases = LANG_ALIASES.get(key, (key,))
    data = profile.model_dump(mode="json")
    for item in data["languages"]:
        if item["language"].lower() in aliases:
            item["level"] = level
            return Profile.model_validate(data)
    return add_item(profile, "languages", {"language": key.capitalize(), "level": level})


def merge_into_profile(profile: Profile, record: AnswerRecord) -> Profile:
    """Apply a saved answer to the profile. Only called when the user consented."""
    if not (record.save_to_profile and record.applies_to and record.answer):
        return profile
    target = record.applies_to
    if target.startswith("language:"):
        return _merge_language(profile, target.split(":", 1)[1], record.answer)
    if target == "skills":
        return add_item(profile, "skills", {"name": record.answer})
    if target == "interests":
        return add_item(profile, "interests", record.answer)
    return set_value(profile, target, record.answer)
