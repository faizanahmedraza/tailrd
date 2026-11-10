"""Structural diff between two profiles, shown before anything is overwritten."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

from tailrd.models.profile import Profile

IGNORED = {"updated_at", "schema_version"}
KEY_FIELDS = ("id", "name", "language", "label")


@dataclass(frozen=True)
class Change:
    path: str
    kind: Literal["added", "removed", "changed"]
    old: Any = None
    new: Any = None


def _item_key(item: dict[str, Any], index: int) -> str:
    for key in KEY_FIELDS:
        if key in item and isinstance(item[key], str):
            return str(item[key])
    return str(index)


def flatten(obj: Any, prefix: str = "") -> dict[str, Any]:
    flat: dict[str, Any] = {}
    if isinstance(obj, dict):
        for key, value in obj.items():
            if not prefix and key in IGNORED:
                continue
            flat.update(flatten(value, f"{prefix}.{key}" if prefix else key))
    elif isinstance(obj, list) and obj and all(isinstance(i, dict) for i in obj):
        for index, item in enumerate(obj):
            flat.update(flatten(item, f"{prefix}[{_item_key(item, index)}]"))
    else:
        flat[prefix] = obj
    return flat


def diff_profiles(old: Profile | None, new: Profile) -> list[Change]:
    before = flatten(old.model_dump(mode="json")) if old else {}
    after = flatten(new.model_dump(mode="json"))
    empty: tuple[Any, ...] = (None, [], "")
    changes: list[Change] = []
    for path in sorted(before.keys() | after.keys()):
        a, b = before.get(path), after.get(path)
        if a == b or (a in empty and b in empty):
            continue
        if path not in before or a in empty:
            changes.append(Change(path, "added", None, b))
        elif path not in after or b in empty:
            changes.append(Change(path, "removed", a, None))
        else:
            changes.append(Change(path, "changed", a, b))
    return changes
