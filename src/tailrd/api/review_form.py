"""Review screen: every field of every entry as one editable form, and applying what was sent."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from tailrd.api.profile_forms import CardField, display_values, fields_for, is_blank, parse_form
from tailrd.api.profile_view import build_sections
from tailrd.errors import ProfileValidationError
from tailrd.models.profile import Profile, split_full_name
from tailrd.profile.edit import VALUE_KEY, add_item, validated

SINGLE = ("contact", "summary", "extras", "personal", "preferences")
LISTS = {
    "links": "contact.links",
    "experience": "experience",
    "education": "education",
    "projects": "projects",
    "skills": "skills",
    "certifications": "certifications",
    "languages": "languages",
    "interests": "interests",
    "references": "references",
}
LABELS = {
    "links": "Link", "experience": "Experience", "education": "Education", "projects": "Project",
    "skills": "Skill", "certifications": "Certification", "languages": "Language",
    "interests": "Interest", "references": "Reference",
}  # fmt: skip


@dataclass
class ReviewEntry:
    prefix: str  # form field prefix, unique per entry
    title: str
    fields: list[CardField]
    vals: dict[str, str]


@dataclass
class ReviewSection:
    key: str
    title: str
    many: bool  # a list: entries can be removed and added
    entries: list[ReviewEntry]
    fields: list[CardField]  # for a blank new entry


def _items(data: dict[str, Any], kind: str) -> list[Any]:
    items: list[Any] = data["contact"]["links"] if kind == "links" else data[kind]
    return items


def review_sections(profile: Profile, layouts: list[tuple[str, str]]) -> list[ReviewSection]:
    data = profile.model_dump(mode="json")
    out: list[ReviewSection] = []
    for sec in build_sections(profile):
        kind = sec.key
        if kind in SINGLE:
            item = data[kind]
            fields = fields_for(
                kind, layouts=layouts, current=item if isinstance(item, dict) else None
            )
            entry = ReviewEntry(
                f"{kind}__", sec.cards[0].title, fields, display_values(fields, item)
            )
            out.append(ReviewSection(kind, sec.title, False, [entry], fields))
            continue
        entries = []
        for i, (item, card) in enumerate(zip(_items(data, kind), sec.cards, strict=True)):
            fields = fields_for(kind, current=item if isinstance(item, dict) else None)
            entries.append(
                ReviewEntry(f"{kind}.{i}__", card.title, fields, display_values(fields, item))
            )
        out.append(ReviewSection(kind, sec.title, True, entries, fields_for(kind)))
    return out


def _sub(form: Mapping[str, Any], prefix: str) -> dict[str, str]:
    return {k[len(prefix) :]: str(v) for k, v in form.items() if k.startswith(prefix)}


def _parsed(label: str, fields: list[CardField], sub: Mapping[str, str]) -> dict[str, Any]:
    try:
        return parse_form(fields, sub)
    except ProfileValidationError as exc:
        raise ProfileValidationError(f"{label}: {exc.user_message}") from exc


def _set(node: dict[str, Any], dotted: str, value: Any) -> None:
    *parents, leaf = dotted.split(".")
    for p in parents:
        node = node[p]
    node[leaf] = value


def apply_review(
    profile: Profile, form: Mapping[str, Any], layouts: list[tuple[str, str]]
) -> Profile:
    """The profile with every edit, removal and new entry from the review form applied."""
    data = profile.model_dump(mode="json")
    for kind in SINGLE:
        sub = _sub(form, f"{kind}__")
        if not sub:
            continue
        item = data[kind]
        current = item if isinstance(item, dict) else None
        fields = fields_for(kind, layouts=layouts, current=current)
        values = _parsed(kind.capitalize(), fields, sub)
        if kind == "summary":
            data["summary"] = values[VALUE_KEY]
        else:
            prev_first = data["contact"].get("first_name", "") if kind == "contact" else ""
            prev_last = data["contact"].get("last_name", "") if kind == "contact" else ""
            for name, value in values.items():
                _set(data[kind], name, value)
            if kind == "contact":
                if "first_name" in sub or "last_name" in sub:
                    first = str(data["contact"].get("first_name") or "").strip()
                    last = str(data["contact"].get("last_name") or "").strip()
                    data["contact"]["first_name"] = first
                    data["contact"]["last_name"] = last
                    data["contact"]["full_name"] = " ".join(p for p in (first, last) if p)
                elif "full_name" in sub:
                    full = str(sub.get("full_name") or "").strip()
                    first, last = split_full_name(full)
                    data["contact"]["first_name"] = first
                    data["contact"]["last_name"] = last
                    data["contact"]["full_name"] = full
                else:
                    data["contact"]["first_name"] = prev_first
                    data["contact"]["last_name"] = prev_last

    added: list[tuple[str, Any]] = []
    for kind, path in LISTS.items():
        fields = fields_for(kind)
        items = _items(data, kind)
        kept: list[Any] = []
        for i, item in enumerate(items):
            prefix = f"{kind}.{i}__"
            if form.get(f"{prefix}delete"):
                continue
            sub = _sub(form, prefix)
            if sub:
                current = item if isinstance(item, dict) else None
                values = _parsed(f"{LABELS[kind]} {i + 1}", fields_for(kind, current=current), sub)
                if VALUE_KEY in values:
                    item = values[VALUE_KEY]
                else:
                    for name, value in values.items():
                        _set(item, name, value)
            kept.append(item)
        items[:] = kept
        news = sorted({int(m[1]) for k in form if (m := re.match(rf"{kind}\.n(\d+)__", k))})
        for n, index in enumerate(news, 1):
            sub = _sub(form, f"{kind}.n{index}__")
            if is_blank(fields, sub):
                continue
            values = _parsed(f"New {LABELS[kind].lower()} {n}", fields, sub)
            added.append((path, values.get(VALUE_KEY, values)))

    result = validated(data)
    for path, item in added:
        result = add_item(result, path, item)
    return result
