"""Edit single profile fields by path, e.g. 'experience[exp-1].company'."""

from __future__ import annotations

import json
import re
from typing import Any

from pydantic import ValidationError

from tailrd.errors import ProfileValidationError
from tailrd.models.profile import Profile, split_full_name

_TOKEN = re.compile(r"([A-Za-z_][\w]*)|\[([^\]]+)\]")
_ID_PREFIX = {
    "experience": "exp",
    "education": "edu",
    "projects": "proj",
    "certifications": "cert",
    "references": "ref",
}
_KEY_FIELDS = ("id", "name", "language", "label")


def _tokens(path: str) -> list[str | int]:
    out: list[str | int] = []
    pos = 0
    for m in _TOKEN.finditer(path):
        if m.start() != pos and path[pos : m.start()] != ".":
            break
        pos = m.end()
        if m[1]:
            out.append(m[1])
        else:
            out.append(int(m[2]) if m[2].isdigit() else m[2])
    if pos != len(path) or not out:
        raise ProfileValidationError(f"'{path}' is not a valid field path.")
    return out


def _find_index(items: list[Any], selector: str | int, path: str) -> int:
    if isinstance(selector, int):
        if 0 <= selector < len(items):
            return selector
    else:
        for i, item in enumerate(items):
            if isinstance(item, dict) and any(item.get(k) == selector for k in _KEY_FIELDS):
                return i
    raise ProfileValidationError(f"'{path}': no item '{selector}'.")


def _walk(data: Any, tokens: list[str | int], path: str) -> tuple[Any, str | int]:
    """Return (container, last_key) for the path."""
    node = data
    for tok in tokens[:-1]:
        node = _step(node, tok, path)
    last = tokens[-1]
    if isinstance(node, list):
        last = _find_index(node, last, path)
    return node, last


def _step(node: Any, tok: str | int, path: str) -> Any:
    if isinstance(node, dict) and isinstance(tok, str) and tok in node:
        return node[tok]
    if isinstance(node, list):
        return node[_find_index(node, tok, path)]
    raise ProfileValidationError(f"'{path}': unknown field '{tok}'.")


def _coerce(raw: str) -> Any:
    text = raw.strip()
    if text and text[0] in "[{":
        try:
            return json.loads(text)
        except ValueError:
            return raw
    if text.lower() in ("null", "none", ""):
        return None
    return raw


def _validated(data: dict[str, Any]) -> Profile:
    try:
        return Profile.model_validate(data)
    except ValidationError as exc:
        first = exc.errors()[0]
        where = ".".join(str(p) for p in first["loc"])
        raise ProfileValidationError(
            f"Invalid value for '{where}': {first['msg']}", detail=str(exc)[:500]
        ) from exc


validated = _validated  # public name for callers that build the data dict themselves


def get_value(profile: Profile, path: str) -> Any:
    data = profile.model_dump(mode="json")
    container, key = _walk(data, _tokens(path), path)
    try:
        return container[key]
    except (KeyError, IndexError, TypeError) as exc:
        raise ProfileValidationError(f"'{path}': unknown field '{key}'.") from exc


def _sync_contact_dict(contact: dict[str, Any], touched_keys: set[str]) -> None:
    if "first_name" in touched_keys or "last_name" in touched_keys:
        first = str(contact.get("first_name") or "").strip()
        last = str(contact.get("last_name") or "").strip()
        contact["first_name"] = first
        contact["last_name"] = last
        contact["full_name"] = " ".join(p for p in (first, last) if p)
    elif "full_name" in touched_keys:
        full = str(contact.get("full_name") or "").strip()
        first, last = split_full_name(full)
        contact["first_name"] = first
        contact["last_name"] = last
        contact["full_name"] = full


def set_value(profile: Profile, path: str, value: str) -> Profile:
    data = profile.model_dump(mode="json")
    tokens = _tokens(path)
    container, key = _walk(data, tokens, path)
    if isinstance(container, dict) and key not in container:
        raise ProfileValidationError(f"'{path}': unknown field '{key}'.")
    container[key] = _coerce(value)
    if tokens[:1] == ["contact"] and isinstance(key, str):
        _sync_contact_dict(data["contact"], {key})
    return _validated(data)


VALUE_KEY = "__value__"


def update_item(profile: Profile, path: str, updates: dict[str, Any]) -> Profile:
    """Set several fields of one item at once. Keys may be dotted ('address.city').

    For an item that is a plain value (a summary, an interest) use the key VALUE_KEY.
    """
    data = profile.model_dump(mode="json")
    tokens = _tokens(path)
    container, key = _walk(data, tokens, path)
    if VALUE_KEY in updates:
        container[key] = updates[VALUE_KEY]
        return _validated(data)
    node = container[key]
    if not isinstance(node, dict):
        raise ProfileValidationError(f"'{path}' is not an item with fields.")
    for name, value in updates.items():
        *parents, leaf = name.split(".")
        target = node
        for p in parents:
            target = target[p]
        if leaf not in target:
            raise ProfileValidationError(f"'{path}': unknown field '{name}'.")
        target[leaf] = value
    if tokens == ["contact"] and isinstance(node, dict):
        _sync_contact_dict(node, set(updates))
    return _validated(data)


def delete_value(profile: Profile, path: str) -> Profile:
    data = profile.model_dump(mode="json")
    container, key = _walk(data, _tokens(path), path)
    if isinstance(container, list):
        del container[int(key)]
    elif isinstance(container, dict) and key in container:
        container[key] = [] if isinstance(container[key], list) else None
    else:
        raise ProfileValidationError(f"'{path}': unknown field '{key}'.")
    return _validated(data)


def add_item(profile: Profile, list_path: str, item: Any) -> Profile:
    data = profile.model_dump(mode="json")
    tokens = _tokens(list_path)
    container, key = _walk(data, tokens, list_path)
    try:
        target = container[key]
    except (KeyError, IndexError, TypeError):
        target = None
    if not isinstance(target, list):
        raise ProfileValidationError(f"'{list_path}' is not a list you can add to.")
    if isinstance(item, dict) and list_path in _ID_PREFIX and "id" not in item:
        taken = {i.get("id") for i in target}
        n = 1
        while f"{_ID_PREFIX[list_path]}-{n}" in taken:
            n += 1
        item = {"id": f"{_ID_PREFIX[list_path]}-{n}", **item}
    target.append(item)
    return _validated(data)
