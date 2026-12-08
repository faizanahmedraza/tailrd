"""Profile persistence: data/profile/profile.json, source/, assets/."""

from __future__ import annotations

import json
import shutil
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from tailrd.errors import ProfileValidationError
from tailrd.fsutil import write_atomic
from tailrd.models.profile import SCHEMA_VERSION, Profile
from tailrd.output.naming import sanitize_component


def migrate(data: dict[str, Any]) -> dict[str, Any]:
    """Upgrade older profile files to the current schema. Version 1 is current."""
    data.setdefault("schema_version", SCHEMA_VERSION)
    return data


class ProfileStore:
    def __init__(self, profile_dir: Path) -> None:
        self.dir = profile_dir
        self.profile_path = profile_dir / "profile.json"
        self.answers_path = profile_dir / "answers.json"
        self.index_path = profile_dir / "index.db"  # local search index (RAG), rebuilt on demand
        self.source_dir = profile_dir / "source"
        self.assets_dir = profile_dir / "assets"
        self.documents_dir = profile_dir / "documents"

    def exists(self) -> bool:
        return self.profile_path.is_file()

    def load(self) -> Profile | None:
        if not self.exists():
            return None
        try:
            raw = json.loads(self.profile_path.read_text(encoding="utf-8"))
            return Profile.model_validate(migrate(raw))
        except (ValueError, ValidationError) as exc:
            raise ProfileValidationError(
                "Your profile file could not be read. It may have been edited by hand with a mistake.",
                detail=str(exc)[:500],
            ) from exc

    def save(self, profile: Profile) -> None:
        validated = Profile.model_validate(profile.model_dump())  # catches in-place edits
        validated.updated_at = datetime.now(UTC)
        write_atomic(
            self.profile_path, (validated.model_dump_json(indent=2) + "\n").encode("utf-8")
        )

    def save_source(self, data: bytes, filename: str) -> Path:
        path = Path(filename)
        name = f"{sanitize_component(path.stem, fallback='cv')}{path.suffix.lower()}"
        target = self.source_dir / name
        write_atomic(target, data)
        return target

    def wipe(self, *, confirm: bool) -> None:
        """Delete the profile, answers, source upload and assets."""
        if not confirm:
            raise ProfileValidationError("Wiping the profile needs explicit confirmation.")
        for path in (self.profile_path, self.answers_path, self.index_path):
            path.unlink(missing_ok=True)
        for folder in (self.source_dir, self.assets_dir, self.documents_dir):
            shutil.rmtree(folder, ignore_errors=True)
