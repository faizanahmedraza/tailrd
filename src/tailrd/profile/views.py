"""What may appear in a CV. Personal fields are opt-in per application."""

from __future__ import annotations

from tailrd.models.documents import PersonalField
from tailrd.models.profile import Profile

ALL_PERSONAL: tuple[PersonalField, ...] = (
    "birth_date",
    "birth_place",
    "nationality",
    "marital_status",
)


def personal_for_cv(profile: Profile, include: set[PersonalField]) -> dict[str, str]:
    """Only the personal fields the user explicitly allowed and that have a value."""
    out: dict[str, str] = {}
    for name in ALL_PERSONAL:
        value = getattr(profile.personal, name)
        if name in include and value:
            out[name] = value.isoformat() if hasattr(value, "isoformat") else str(value)
    return out
