"""Which Gmail account belongs to which profile, saved in the settings file."""

from __future__ import annotations

from pathlib import Path

from pydantic import SecretStr

from tailrd.config import Settings
from tailrd.profile.registry import ProfileInfo, ProfileRegistry
from tailrd.settings_store import check_env_values, update_env_file

Account = tuple[str, str]  # address, app password


def account_values(address: str, password: str) -> dict[str, str]:
    return {"TAILRD_GMAIL_ADDRESS": address, "TAILRD_GMAIL_APP_PASSWORD": password}


def own_accounts_value(accounts: dict[str, Account]) -> str:
    """The TAILRD_GMAIL_ACCOUNTS line; an account without an address is left out."""
    for address, password in accounts.values():
        check_env_values(account_values(address, password))
    return ",".join(f"{i}:{a}:{p}" for i, (a, p) in accounts.items() if a)


def forget_account(
    settings: Settings, env_path: Path, deleted_id: str, new_first_id: str = "", *, separate: bool
) -> None:
    """Remove a deleted profile's account, so that no other profile reads its mail.

    new_first_id: set when the first profile was deleted. The next one takes over the main
    account's place, so it brings its own account along, or none after a complete switch."""
    own, main = settings.own_gmail_accounts, None
    if new_first_id:
        main = own.pop(new_first_id, None)
        if main is None and separate and settings.gmail_address:
            main = ("", "")
    own.pop(deleted_id, None)
    values = account_values(*main) if main is not None else {}
    if len(own) != len(settings.own_gmail_accounts):
        values["TAILRD_GMAIL_ACCOUNTS"] = own_accounts_value(own)
    if not values:
        return
    update_env_file(env_path, values)
    settings.gmail_accounts = SecretStr(own_accounts_value(own))
    if main is not None:
        settings.gmail_address, settings.gmail_app_password = main[0], SecretStr(main[1])


def delete_with_account(settings: Settings, env_path: Path, profile_id: str) -> ProfileInfo:
    """Delete a profile, its files and its Gmail account."""
    registry = ProfileRegistry(settings.data_dir)
    was_first = registry.list()[0].id == profile_id
    info = registry.delete(profile_id)
    new_first = registry.list()[0].id if was_first else ""
    forget_account(settings, env_path, info.id, new_first, separate=registry.separate)
    return info
