"""Shared declarative policy loader for Tailrd agent hooks.

Reads `.agents/policy.json` and optionally merges machine-local overrides from
`.agents/policy.local.json` (git-ignored). Uses Python stdlib only.
"""

from __future__ import annotations

import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
POLICY_REL_PATH = Path(".agents") / "policy.json"
LOCAL_POLICY_REL_PATH = Path(".agents") / "policy.local.json"


@dataclass(frozen=True)
class DenyRule:
    pattern: re.Pattern[str]
    reason: str


@dataclass(frozen=True)
class SecretPattern:
    pattern: re.Pattern[str]
    label: str


@dataclass(frozen=True)
class OffLimitsConfig:
    blocked_filenames: frozenset[str] = field(default_factory=lambda: frozenset({".env"}))
    blocked_filename_prefixes: tuple[str, ...] = (".env.",)
    allowed_filename_exceptions: frozenset[str] = field(
        default_factory=lambda: frozenset({".env.example", ".env.sample", ".env.template"})
    )
    blocked_dirs: frozenset[str] = field(default_factory=lambda: frozenset({"data", "output"}))
    allowed_subpaths: tuple[tuple[str, ...], ...] = ()
    blocked_paths: tuple[tuple[str, ...], ...] = (
        (".claude", "settings.local.json"),
        (".agents", "policy.local.json"),
    )
    read_only_dirs: frozenset[str] = field(default_factory=lambda: frozenset({".venv", ".git"}))
    protected_guardrail_paths: tuple[tuple[str, ...], ...] = (
        (".agents", "hooks.json"),
        (".agents", "policy.json"),
        (".claude", "settings.json"),
        ("scripts", "hooks"),
    )


@dataclass(frozen=True)
class PostEditConfig:
    auto_format_python: bool = True
    ruff_check_python: bool = True
    validate_json: bool = True
    validate_yaml: bool = True
    secret_scan: bool = True
    skip_dirs: frozenset[str] = field(
        default_factory=lambda: frozenset(
            {".git", ".venv", "data", "output", ".mypy_cache", ".ruff_cache"}
        )
    )
    extra_secret_patterns: tuple[SecretPattern, ...] = ()


@dataclass(frozen=True)
class AgentPolicy:
    off_limits: OffLimitsConfig
    allow_commands: tuple[re.Pattern[str], ...]
    deny_commands: tuple[DenyRule, ...]
    post_edit: PostEditConfig
    ask_commands: tuple[DenyRule, ...] = ()


def _split_rel(raw: str) -> tuple[str, ...]:
    return tuple(part for part in raw.replace("\\", "/").split("/") if part)


def _read_json_dict(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def _compile_deny_rules(items: list[Any]) -> list[DenyRule]:
    rules: list[DenyRule] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        pat = item.get("pattern")
        reason = item.get("reason")
        if not isinstance(pat, str) or not isinstance(reason, str):
            continue
        flags = re.IGNORECASE if item.get("ignore_case") else 0
        try:
            rules.append(DenyRule(re.compile(pat, flags), reason))
        except re.error:
            continue
    return rules


def _compile_patterns(items: list[Any]) -> list[re.Pattern[str]]:
    compiled: list[re.Pattern[str]] = []
    for item in items:
        if not isinstance(item, str):
            continue
        try:
            compiled.append(re.compile(item))
        except re.error:
            continue
    return compiled


def _compile_secret_patterns(items: list[Any]) -> list[SecretPattern]:
    compiled: list[SecretPattern] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        pat = item.get("pattern")
        label = item.get("label")
        if not isinstance(pat, str) or not isinstance(label, str):
            continue
        flags = re.IGNORECASE if item.get("ignore_case") else 0
        try:
            compiled.append(SecretPattern(re.compile(pat, flags), label))
        except re.error:
            continue
    return compiled


def _merge_list(base: dict[str, Any], local: dict[str, Any], key: str) -> list[Any]:
    out: list[Any] = []
    for src in (base, local):
        val = src.get(key)
        if isinstance(val, list):
            out.extend(val)
    return out


def _subdict(obj: dict[str, Any], key: str) -> dict[str, Any]:
    val = obj.get(key)
    return val if isinstance(val, dict) else {}


def _as_str_list(obj: dict[str, Any], key: str) -> list[str]:
    val = obj.get(key)
    if not isinstance(val, list):
        return []
    return [x for x in val if isinstance(x, str)]


def load_policy(repo_root: Path = REPO_ROOT) -> AgentPolicy:
    """Load `.agents/policy.json` merged with optional `.agents/policy.local.json`."""
    base = _read_json_dict(repo_root / POLICY_REL_PATH)
    local = _read_json_dict(repo_root / LOCAL_POLICY_REL_PATH)

    base_ol = _subdict(base, "off_limits")
    local_ol = _subdict(local, "off_limits")
    defaults = OffLimitsConfig()

    blocked_filenames = (
        frozenset(_as_str_list(base_ol, "blocked_filenames")) or defaults.blocked_filenames
    ) | frozenset(_as_str_list(local_ol, "blocked_filenames"))

    prefixes = tuple(
        dict.fromkeys(
            (
                _as_str_list(base_ol, "blocked_filename_prefixes")
                or list(defaults.blocked_filename_prefixes)
            )
            + _as_str_list(local_ol, "blocked_filename_prefixes")
        )
    )

    exceptions = (
        frozenset(_as_str_list(base_ol, "allowed_filename_exceptions"))
        or defaults.allowed_filename_exceptions
    ) | frozenset(_as_str_list(local_ol, "allowed_filename_exceptions"))

    blocked_dirs = (
        frozenset(_as_str_list(base_ol, "blocked_dirs")) or defaults.blocked_dirs
    ) | frozenset(_as_str_list(local_ol, "blocked_dirs"))

    allowed_subpaths = tuple(
        dict.fromkeys(
            (
                [_split_rel(p) for p in _as_str_list(base_ol, "allowed_subpaths")]
                or list(defaults.allowed_subpaths)
            )
            + [_split_rel(p) for p in _as_str_list(local_ol, "allowed_subpaths")]
        )
    )

    blocked_paths = tuple(
        dict.fromkeys(
            (
                [_split_rel(p) for p in _as_str_list(base_ol, "blocked_paths")]
                or list(defaults.blocked_paths)
            )
            + [_split_rel(p) for p in _as_str_list(local_ol, "blocked_paths")]
        )
    )

    read_only_dirs = (
        frozenset(_as_str_list(base_ol, "read_only_dirs")) or defaults.read_only_dirs
    ) | frozenset(_as_str_list(local_ol, "read_only_dirs"))

    protected_paths = tuple(
        dict.fromkeys(
            (
                [_split_rel(p) for p in _as_str_list(base_ol, "protected_guardrail_paths")]
                or list(defaults.protected_guardrail_paths)
            )
            + [_split_rel(p) for p in _as_str_list(local_ol, "protected_guardrail_paths")]
        )
    )

    off_limits = OffLimitsConfig(
        blocked_filenames=blocked_filenames,
        blocked_filename_prefixes=prefixes,
        allowed_filename_exceptions=exceptions,
        blocked_dirs=blocked_dirs,
        allowed_subpaths=allowed_subpaths,
        blocked_paths=blocked_paths,
        read_only_dirs=read_only_dirs,
        protected_guardrail_paths=protected_paths,
    )

    allow_commands = tuple(_compile_patterns(_merge_list(base, local, "allow_commands")))
    ask_commands = tuple(_compile_deny_rules(_merge_list(base, local, "ask_commands")))
    deny_commands = tuple(_compile_deny_rules(_merge_list(base, local, "deny_commands")))

    base_pe = _subdict(base, "post_edit")
    local_pe = _subdict(local, "post_edit")
    pe_merged = {**base_pe, **local_pe}
    pe_defaults = PostEditConfig()

    skip_dirs = (
        frozenset(_as_str_list(base_pe, "skip_dirs")) or pe_defaults.skip_dirs
    ) | frozenset(_as_str_list(local_pe, "skip_dirs"))

    extra_secrets = tuple(
        _compile_secret_patterns(_merge_list(base_pe, local_pe, "extra_secret_patterns"))
    )

    post_edit = PostEditConfig(
        auto_format_python=bool(
            pe_merged.get("auto_format_python", pe_defaults.auto_format_python)
        ),
        ruff_check_python=bool(pe_merged.get("ruff_check_python", pe_defaults.ruff_check_python)),
        validate_json=bool(pe_merged.get("validate_json", pe_defaults.validate_json)),
        validate_yaml=bool(pe_merged.get("validate_yaml", pe_defaults.validate_yaml)),
        secret_scan=bool(pe_merged.get("secret_scan", pe_defaults.secret_scan)),
        skip_dirs=skip_dirs,
        extra_secret_patterns=extra_secrets,
    )

    return AgentPolicy(
        off_limits=off_limits,
        allow_commands=allow_commands,
        deny_commands=deny_commands,
        post_edit=post_edit,
        ask_commands=ask_commands,
    )


# ---- automation preferences (read by agents, never by Tailrd itself) ---------------------------

AUTOMATION_CHOICES: dict[str, frozenset[str]] = {
    # agent_web: the agent's own web search (no .env credits); tailrd: Tailrd's built-in search.
    "job_search": frozenset({"agent_web", "tailrd"}),
    # Where search criteria come from. ask: ask once per session; saved: the user's saved
    # search preferences (`tailrd search prefs`); profile: derived from the profile.
    "search_criteria": frozenset({"ask", "saved", "profile"}),
    # ask: ask once per session before the 3-reviewer panel (extra AI calls); on / off: fixed.
    "review_panel": frozenset({"ask", "on", "off"}),
    # ask: ask once per session; review: wait for approval before Submit; autopilot: submit.
    "submission_mode": frozenset({"ask", "review", "autopilot"}),
    "auto_upload_additional_docs": frozenset({"when_requested", "always", "never"}),
    # Document choices, asked once per apply request when "ask". cv_format: resume = one page,
    # cv = full CV. include_photo / include_signature: only asked when one is stored.
    "cv_format": frozenset({"ask", "resume", "cv"}),
    "include_photo": frozenset({"ask", "yes", "no"}),
    "include_signature": frozenset({"ask", "yes", "no"}),
    # Skip jobs that require a higher German level than this.
    "max_german_level": frozenset({"A1", "A2", "B1", "B2", "C1", "C2"}),
    # tell_me_first: list PhD positions for the user, never apply on their own.
    "phd_positions": frozenset({"tell_me_first", "apply", "skip"}),
}
# Whole numbers with their allowed range.
AUTOMATION_NUMBERS: dict[str, tuple[int, int]] = {
    "follow_up_days": (1, 60),
    # Salary to give: the bottom of the published range when it is above this, else this.
    "salary_floor_eur": (1, 1_000_000),
    # Skip jobs that require more years of experience than this.
    "max_years_required": (0, 50),
}
OPTIONAL_LIMITS = ("salary_floor_eur", "max_german_level", "max_years_required")
HARD_STOPS = ("login", "2fa", "captcha", "anti_bot", "missing_required_question")
AUTOMATION_DEFAULTS: dict[str, Any] = {
    "job_search": "agent_web",
    "search_criteria": "ask",
    "review_panel": "ask",
    "submission_mode": "ask",
    "allow_file_uploads": True,
    "auto_upload_additional_docs": "when_requested",
    "cv_format": "ask",
    "include_photo": "ask",
    "include_signature": "ask",
    "follow_up_days": 7,
    "salary_floor_eur": None,
    "max_german_level": None,
    "max_years_required": None,
    "phd_positions": "tell_me_first",
    "stop_on": list(HARD_STOPS),
}


def load_automation(repo_root: Path = REPO_ROOT) -> dict[str, Any]:
    """Merged automation preferences; invalid values fall back to the safe default.

    Hard stops (login/2FA, CAPTCHA/anti-bot, missing required questions) can be added to locally
    but never removed."""
    merged: dict[str, Any] = dict(AUTOMATION_DEFAULTS)
    for src in (
        _read_json_dict(repo_root / POLICY_REL_PATH),
        _read_json_dict(repo_root / LOCAL_POLICY_REL_PATH),
    ):
        auto = _subdict(src, "automation")
        for key, allowed in AUTOMATION_CHOICES.items():
            if auto.get(key) in allowed:
                merged[key] = auto[key]
        if isinstance(auto.get("allow_file_uploads"), bool):
            merged["allow_file_uploads"] = auto["allow_file_uploads"]
        for key, (low, high) in AUTOMATION_NUMBERS.items():
            number = auto.get(key)
            if isinstance(number, int) and not isinstance(number, bool) and low <= number <= high:
                merged[key] = number
        for key in OPTIONAL_LIMITS:  # null switches a limit off
            if key in auto and auto[key] is None:
                merged[key] = None
        extra = [s for s in _as_str_list(auto, "stop_on") if s not in merged["stop_on"]]
        merged["stop_on"] = [*merged["stop_on"], *extra]
    return merged


def main(argv: list[str]) -> int:
    if argv[1:] == ["automation"]:
        sys.stdout.write(json.dumps(load_automation(), indent=2) + "\n")
        return 0
    sys.stderr.write("Usage: policy.py automation\n")
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
