"""Several profiles side by side. One is active; the first one keeps the original data/profile folder."""

from __future__ import annotations

import json
import os
import re
import shutil
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from tailrd.errors import ProfileValidationError
from tailrd.fsutil import write_atomic

DEFAULT_ID = "default"
DEFAULT_NAME = "My profile"
MAX_PROFILES = 12
MAX_NAME = 60
ROLES_FILE = "suggested_roles.json"
PIN_ENV = "TAILRD_PROFILE"  # fixes one agent session (or CLI call) to one profile
OUTPUT_SUB = "_Profiles"  # folder in the output folder for profiles that keep their own jobs


@dataclass(frozen=True)
class ProfileInfo:
    id: str
    name: str


def _slug(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return slug[:30] or "profile"


def clean_name(name: str) -> str:
    name = " ".join(name.split())
    if not name:
        raise ProfileValidationError("Give the profile a name.")
    if len(name) > MAX_NAME:
        raise ProfileValidationError(f"The name can have at most {MAX_NAME} characters.")
    return name


class ProfileRegistry:
    """Reads and writes data/profiles.json. Without that file there is just one profile."""

    def __init__(self, data_dir: Path) -> None:
        self.data_dir = data_dir
        self.path = data_dir / "profiles.json"

    def _load(self) -> tuple[str, list[ProfileInfo]]:
        profiles = [ProfileInfo(DEFAULT_ID, DEFAULT_NAME)]
        active = DEFAULT_ID
        if self.path.is_file():
            try:
                raw = json.loads(self.path.read_text(encoding="utf-8"))
                listed = [
                    ProfileInfo(str(p["id"]), str(p["name"]))
                    for p in raw.get("profiles", [])
                    if re.fullmatch(r"[a-z0-9-]{1,40}", str(p.get("id", "")))
                ]
                if listed:
                    profiles = listed
                active = str(raw.get("active", profiles[0].id))
            except (OSError, ValueError, KeyError, TypeError):
                pass  # a damaged index falls back to the single default profile
        if active not in {p.id for p in profiles}:
            active = profiles[0].id
        return active, profiles

    @property
    def pinned(self) -> str:
        """The profile id this process is fixed to with TAILRD_PROFILE, or empty. Read from the
        environment only, never from the settings file, so other sessions are not affected."""
        return os.environ.get(PIN_ENV, "").strip()

    def check_free(self) -> None:
        """Raise when this session is fixed to one profile, so it cannot change the profiles."""
        if self.pinned:
            raise ProfileValidationError(
                f"This session is fixed to the profile '{self.pinned}' ({PIN_ENV}). "
                f"Switch or change profiles in the web page, or in a session without {PIN_ENV}."
            )

    def _current(self) -> tuple[str, list[ProfileInfo]]:
        """The profile to work with and all profiles. A fixed profile that does not exist is an
        error: falling back to another one would mix up two people's data."""
        active, profiles = self._load()
        pin = self.pinned
        if not pin:
            return active, profiles
        if pin not in {p.id for p in profiles}:
            known = ", ".join(p.id for p in profiles)
            raise ProfileValidationError(
                f"{PIN_ENV} is set to '{pin}', but there is no such profile. Use one of: {known}."
            )
        return pin, profiles

    @property
    def separate(self) -> bool:
        """True after a complete switch: each profile sees only its own applications, unfinished
        jobs and search preferences. False: all profiles share them. A fixed session is always
        separate."""
        if self.pinned:
            return True
        try:
            return json.loads(self.path.read_text(encoding="utf-8")).get("separate") is True
        except (OSError, ValueError, AttributeError):
            return False

    def _save(self, active: str, profiles: list[ProfileInfo], separate: bool | None = None) -> None:
        data = {
            "active": active,
            "separate": self.separate if separate is None else separate,
            "profiles": [{"id": p.id, "name": p.name} for p in profiles],
        }
        write_atomic(self.path, json.dumps(data, indent=2, ensure_ascii=False).encode("utf-8"))

    def list(self) -> list[ProfileInfo]:
        return self._load()[1]

    @property
    def active_id(self) -> str:
        return self._current()[0]

    def get(self, profile_id: str) -> ProfileInfo:
        for p in self.list():
            if p.id == profile_id:
                return p
        raise ProfileValidationError("That profile does not exist.")

    def active(self) -> ProfileInfo:
        return self.get(self.active_id)

    def dir_of(self, profile_id: str) -> Path:
        """The first profile keeps data/profile so existing installs need no migration."""
        first = self.list()[0].id
        return self.data_dir / ("profile" if profile_id == first else f"profiles/{profile_id}")

    def active_dir(self) -> Path:
        return self.dir_of(self.active_id)

    def switch(self, profile_id: str, *, separate: bool | None = None) -> ProfileInfo:
        """separate: True for a complete switch, False for the profile only, None as it was."""
        info = self.get(profile_id)
        if info.id == self.pinned and separate is not False:
            return info  # already the fixed one
        self.check_free()
        self._save(info.id, self.list(), separate)
        if self.separate:
            self._drop_copied_roles(info.id)
        return info

    def _drop_copied_roles(self, profile_id: str) -> None:
        """Copies made up to 0.39.1 took over the role suggestions. A copy is always listed after
        its source, so only a file that an earlier profile still has is removed."""
        own = self.dir_of(profile_id) / ROLES_FILE
        if not own.is_file():
            return
        for p in self.list():
            if p.id == profile_id:
                return
            source = self.dir_of(p.id) / ROLES_FILE
            if source.is_file() and source.read_bytes() == own.read_bytes():
                own.unlink()
                return

    def visible(self) -> Callable[[str], bool]:
        """Whether a job made with this profile id is shown now. The first profile also shows
        jobs without an owner (made before profiles were noted, or of a deleted profile)."""
        active, profiles = self._current()
        if not self.separate:
            return lambda _owner: True
        others = {p.id for p in profiles} - {active}
        first = active == profiles[0].id
        return lambda owner: owner == active or (first and owner not in others)

    @property
    def own_id(self) -> str:
        """The active profile's id when it keeps its own Gmail account and folders. Empty when it
        uses the main ones: profiles are shared, or it is the first profile."""
        active, profiles = self._current()
        return "" if not self.separate or active == profiles[0].id else active

    def output_sub(self) -> Path:
        """Where this profile's job folders go inside the output folder, so that the same job
        applied for with two separate profiles keeps two sets of documents."""
        return Path(OUTPUT_SUB) / self.own_id if self.own_id else Path()

    def search_prefs_path(self) -> Path:
        own = self.active_dir() / "job_search.json"
        if self.separate and (self.own_id or own.is_file()):
            return own
        return self.data_dir / "job_search.json"

    def create(self, name: str, *, copy_from: str | None = None) -> ProfileInfo:
        self.check_free()
        name = clean_name(name)
        active, profiles = self._load()
        if len(profiles) >= MAX_PROFILES:
            raise ProfileValidationError(f"You can keep at most {MAX_PROFILES} profiles.")
        if any(p.name.lower() == name.lower() for p in profiles):
            raise ProfileValidationError("A profile with this name already exists.")
        taken = {p.id for p in profiles}
        base = _slug(name)
        new_id, n = base, 2
        while new_id in taken:
            new_id, n = f"{base}-{n}", n + 1
        info = ProfileInfo(new_id, name)
        if copy_from is not None:
            source = self.dir_of(self.get(copy_from).id)
            if source.is_dir():
                # role suggestions describe the old profile, the copy is made to be changed
                skip = shutil.ignore_patterns(ROLES_FILE)
                shutil.copytree(source, self.dir_of(new_id), dirs_exist_ok=True, ignore=skip)
        self._save(active, [*profiles, info])
        return info

    def rename(self, profile_id: str, name: str) -> ProfileInfo:
        self.check_free()
        name = clean_name(name)
        active, profiles = self._load()
        if any(p.id != profile_id and p.name.lower() == name.lower() for p in profiles):
            raise ProfileValidationError("A profile with this name already exists.")
        renamed = [ProfileInfo(p.id, name) if p.id == profile_id else p for p in profiles]
        if renamed == profiles:
            self.get(profile_id)
        self._save(active, renamed)
        return ProfileInfo(profile_id, name)

    def delete(self, profile_id: str) -> ProfileInfo:
        """Remove a profile and its files. The last remaining profile cannot be deleted."""
        self.check_free()
        active, profiles = self._load()
        info = self.get(profile_id)
        if len(profiles) == 1:
            raise ProfileValidationError("You need at least one profile.")
        folder = self.dir_of(profile_id)
        remaining = [p for p in profiles if p.id != profile_id]
        # The first profile owns data/profile; hand that folder to nobody, just empty it.
        if profile_id == profiles[0].id:
            if folder.is_dir():
                shutil.rmtree(folder)
            moved = self.data_dir / f"profiles/{remaining[0].id}"
            if moved.is_dir():
                shutil.move(str(moved), str(folder))
        elif folder.is_dir():
            shutil.rmtree(folder)
        self._save(remaining[0].id if active == profile_id else active, remaining)
        return info
