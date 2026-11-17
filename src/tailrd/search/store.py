"""Persistence for saved job search preferences (data/job_search.json). Listings are never stored."""

from __future__ import annotations

import json
from pathlib import Path

from pydantic import ValidationError

from tailrd.errors import ProfileValidationError
from tailrd.fsutil import write_atomic
from tailrd.search.models import SearchPreferences, SearchPreferencesStoreModel


class SearchPreferencesStore:
    def __init__(self, path: Path) -> None:
        self.path = path

    def load_all(self) -> SearchPreferencesStoreModel:
        if not self.path.is_file():
            return SearchPreferencesStoreModel()
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            return SearchPreferencesStoreModel.model_validate(raw)
        except (OSError, ValueError, ValidationError) as exc:
            raise ProfileValidationError(
                "Your saved job search preferences file could not be read.",
                detail=str(exc),
            ) from exc

    def _write(self, model: SearchPreferencesStoreModel) -> None:
        write_atomic(self.path, model.model_dump_json(indent=2).encode("utf-8"))

    def get(self, name: str | None = None) -> SearchPreferences | None:
        data = self.load_all()
        target = (name or data.active_name).casefold()
        for item in data.profiles:
            if item.name.casefold() == target:
                return item
        return data.profiles[0] if (name is None and data.profiles) else None

    def save(self, prefs: SearchPreferences) -> SearchPreferencesStoreModel:
        data = self.load_all()
        updated: list[SearchPreferences] = []
        replaced = False
        for item in data.profiles:
            if item.name.casefold() == prefs.name.casefold():
                updated.append(prefs)
                replaced = True
            else:
                updated.append(item)
        if not replaced:
            updated.append(prefs)
        data = SearchPreferencesStoreModel(
            schema_version=data.schema_version,
            active_name=prefs.name,
            profiles=updated,
        )
        self._write(data)
        return data

    def set_active(self, name: str) -> SearchPreferencesStoreModel:
        data = self.load_all()
        match = next((p for p in data.profiles if p.name.casefold() == name.casefold()), None)
        if match is None:
            raise ProfileValidationError(f"Saved preference set '{name}' was not found.")
        data = SearchPreferencesStoreModel(
            schema_version=data.schema_version,
            active_name=match.name,
            profiles=data.profiles,
        )
        self._write(data)
        return data

    def delete(self, name: str) -> SearchPreferencesStoreModel:
        data = self.load_all()
        kept = [p for p in data.profiles if p.name.casefold() != name.casefold()]
        active = data.active_name
        if not any(p.name.casefold() == active.casefold() for p in kept):
            active = kept[0].name if kept else "Default"
        data = SearchPreferencesStoreModel(
            schema_version=data.schema_version,
            active_name=active,
            profiles=kept,
        )
        self._write(data)
        return data
