"""PreToolUse guardrail hook for Tailrd (Antigravity, Claude Code, Codex, Cursor / Grok Build).

Loads rules declaratively from `.agents/policy.json` (plus optional git-ignored
`.agents/policy.local.json`) and enforces:
- Hard deny on destructive shell commands (Unix + Windows PowerShell) and secret exfiltration.
- Hard deny on reading/editing off-limits paths (.env, data/, output/, local override files).
- Explicit confirmation (`ask`) when modifying guardrail configs or hook scripts themselves.
- Explicit allowlist for safe read, lint, type-check, test, and read-only tailrd CLI commands.

Codex passes `codex` as the first argument (its payload looks like Claude Code's); the other
agents are recognised from their payload.
"""

from __future__ import annotations

import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

_HOOKS_DIR = str(Path(__file__).resolve().parent)
if _HOOKS_DIR not in sys.path:
    sys.path.insert(0, _HOOKS_DIR)

from policy import REPO_ROOT, AgentPolicy, load_policy  # noqa: E402

FILE_TOOLS = frozenset(
    {
        "read_file", "edit_file", "write_file",
        "Read", "Edit", "Write", "MultiEdit", "NotebookEdit", "Grep", "Glob",
    }
)  # fmt: skip
READ_ONLY_FILE_TOOLS = frozenset({"read_file", "Read", "Grep", "Glob"})
SHELL_TOOLS = frozenset({"run_command", "Bash", "PowerShell"})
PATCH_TOOLS = frozenset({"apply_patch"})
# Codex apply_patch headers naming every file the patch touches.
PATCH_FILE_RE = re.compile(
    r"^\*\*\* (?:(?:Add|Update|Delete) File|Move to): (.+?)\s*$", re.MULTILINE
)

# Commands containing shell chaining, redirection, or subshells never auto-allow. PowerShell also
# runs whatever stands in plain parentheses or braces: git diff (Get-Content x).
SHELL_META_RE = re.compile(r"[;&|`<>({\n]")


@dataclass(frozen=True)
class GuardDecision:
    decision: str  # "allow", "deny", "ask"
    reason: str
    auto_approve: bool = False  # on the safe-command allowlist: skip the agent's own prompt
    force_ask: bool = False  # explicitly ask even when an agent's own allow rules might match


def _resolve_repo_relative(raw_path: str, repo_root: Path = REPO_ROOT) -> tuple[Path | None, Path]:
    candidate = Path(raw_path)
    resolved = candidate.resolve() if candidate.is_absolute() else (repo_root / candidate).resolve()
    root_resolved = repo_root.resolve()
    try:
        rel = resolved.relative_to(root_resolved)
    except ValueError:
        return None, resolved
    return rel, resolved


def _matches_prefix(parts: tuple[str, ...], prefix: tuple[str, ...]) -> bool:
    return bool(prefix) and len(parts) >= len(prefix) and parts[: len(prefix)] == prefix


def is_off_limits_path(
    raw_path: str,
    repo_root: Path = REPO_ROOT,
    policy: AgentPolicy | None = None,
) -> str | None:
    """Return a block reason if `raw_path` targets an off-limits secret or PII path."""
    if not raw_path.strip():
        return None
    active_policy = policy or load_policy(repo_root)
    ol = active_policy.off_limits

    rel, resolved = _resolve_repo_relative(raw_path, repo_root)
    name = resolved.name

    if name not in ol.allowed_filename_exceptions and (
        name in ol.blocked_filenames
        or any(name.startswith(prefix) for prefix in ol.blocked_filename_prefixes)
    ):
        return f"Access to secret file `{name}` is blocked; inspect `.env.example` instead."

    if rel is None or not rel.parts:
        return None

    parts = rel.parts
    if any(_matches_prefix(parts, sub) for sub in ol.allowed_subpaths):
        return None

    if any(_matches_prefix(parts, blocked) for blocked in ol.blocked_paths):
        return f"Direct access to machine-local `{rel.as_posix()}` is blocked."

    if parts[0] in ol.blocked_dirs:
        return f"Direct access to `{parts[0]}/` (user data or generated PII) is blocked."

    return None


def evaluate_file_tool(
    tool_name: str,
    raw_path: str,
    repo_root: Path = REPO_ROOT,
    policy: AgentPolicy | None = None,
) -> GuardDecision:
    active_policy = policy or load_policy(repo_root)
    ol = active_policy.off_limits

    reason = is_off_limits_path(raw_path, repo_root=repo_root, policy=active_policy)
    if reason:
        return GuardDecision("deny", reason)

    rel, _ = _resolve_repo_relative(raw_path, repo_root=repo_root)
    if rel is None:
        return GuardDecision("ask", "Target path is outside the Tailrd repository.")

    is_write = tool_name not in READ_ONLY_FILE_TOOLS
    if is_write and rel.parts and rel.parts[0] in ol.read_only_dirs:
        return GuardDecision("deny", f"Direct edits inside `{rel.parts[0]}/` are blocked.")

    if is_write and any(_matches_prefix(rel.parts, p) for p in ol.protected_guardrail_paths):
        return GuardDecision(
            "ask",
            f"Modifying guardrail file `{rel.as_posix()}` requires explicit confirmation.",
        )

    return GuardDecision("allow", "Path is within allowed workspace boundaries.")


def evaluate_shell_command(
    command: str,
    repo_root: Path = REPO_ROOT,
    policy: AgentPolicy | None = None,
) -> GuardDecision:
    stripped = command.strip()
    if not stripped:
        return GuardDecision("ask", "Empty command.")

    active_policy = policy or load_policy(repo_root)

    for rule in active_policy.deny_commands:
        if rule.pattern.search(stripped):
            return GuardDecision("deny", rule.reason)

    for rule in active_policy.ask_commands:
        if rule.pattern.search(stripped):
            return GuardDecision("ask", rule.reason, force_ask=True)

    if not SHELL_META_RE.search(stripped):
        for allow_pattern in active_policy.allow_commands:
            if allow_pattern.search(stripped):
                return GuardDecision(
                    "allow", "Matches safe read/test command allowlist.", auto_approve=True
                )

    return GuardDecision("ask", "Command is not on the automatic allowlist; confirmation required.")


def patch_file_paths(patch: str) -> list[str]:
    """Every file a Codex `apply_patch` adds, updates, deletes or moves to."""
    return [m.group(1) for m in PATCH_FILE_RE.finditer(patch)]


def evaluate_patch(
    patch: str, repo_root: Path = REPO_ROOT, policy: AgentPolicy | None = None
) -> GuardDecision:
    """The strictest decision over all files in a patch: deny beats ask beats allow."""
    active_policy = policy or load_policy(repo_root)
    paths = patch_file_paths(patch)
    if not paths:
        return GuardDecision("ask", "Patch names no files; normal permissions apply.")
    decisions = [
        evaluate_file_tool("edit_file", path, repo_root=repo_root, policy=active_policy)
        for path in paths
    ]
    for level in ("deny", "ask"):
        for decision in decisions:
            if decision.decision == level:
                return decision
    return GuardDecision("allow", "Every patched file is within allowed workspace boundaries.")


def evaluate_codex(
    payload: dict[str, Any], repo_root: Path = REPO_ROOT, policy: AgentPolicy | None = None
) -> GuardDecision:
    tool_name = str(payload.get("tool_name", ""))
    args = payload.get("tool_input") or {}
    command = str(args.get("command", "")) if isinstance(args, dict) else ""
    if tool_name in SHELL_TOOLS:
        return evaluate_shell_command(command, repo_root=repo_root, policy=policy)
    if tool_name in PATCH_TOOLS:
        decision = evaluate_patch(command, repo_root=repo_root, policy=policy)
        if decision.decision == "allow":
            # Never auto-approve edits: Codex's own approval mode applies.
            return GuardDecision("ask", "Edit allowed by policy; normal permissions apply.")
        return decision
    return GuardDecision("allow", "Tool not restricted by command/file guard.")


def evaluate_payload(
    payload: dict[str, Any],
    repo_root: Path = REPO_ROOT,
    policy: AgentPolicy | None = None,
    agent: str = "",
) -> tuple[str, GuardDecision]:
    """Detect caller format ('antigravity', 'claude', 'codex', 'cursor') and return decision."""
    active_policy = policy or load_policy(repo_root)

    if agent == "codex":
        return "codex", evaluate_codex(payload, repo_root=repo_root, policy=active_policy)
    if "toolCall" in payload:
        caller = "antigravity"
        tool_call = payload.get("toolCall") or {}
        tool_name = str(tool_call.get("name", ""))
        args = tool_call.get("args") or {}
        command = str(args.get("CommandLine", ""))
        file_path = str(args.get("Path", ""))
    elif "tool_name" in payload:
        caller = "claude"
        tool_name = str(payload.get("tool_name", ""))
        args = payload.get("tool_input") or {}
        command = str(args.get("command", ""))
        file_path = str(
            args.get("file_path", "") or args.get("notebook_path", "") or args.get("path", "")
        )
    elif "command" in payload:
        caller = "cursor"
        return caller, evaluate_shell_command(
            str(payload.get("command", "")),
            repo_root=repo_root,
            policy=active_policy,
        )
    elif "file_path" in payload:
        caller = "cursor"
        decision = evaluate_file_tool(
            "read_file",
            str(payload.get("file_path", "")),
            repo_root=repo_root,
            policy=active_policy,
        )
        if decision.decision == "ask":
            # beforeReadFile only knows allow/deny; secret and PII paths are already denied.
            return caller, GuardDecision("allow", decision.reason)
        return caller, decision
    else:
        return "antigravity", GuardDecision("allow", "Unrecognized payload; no restriction.")

    if tool_name in SHELL_TOOLS:
        return caller, evaluate_shell_command(command, repo_root=repo_root, policy=active_policy)
    if tool_name in FILE_TOOLS:
        if not file_path.strip() and tool_name in {"Grep", "Glob"}:
            # Grep/Glob without a path search the working folder; their own rules apply.
            return caller, GuardDecision("ask", "No explicit path; normal permissions apply.")
        decision = evaluate_file_tool(
            tool_name, file_path, repo_root=repo_root, policy=active_policy
        )
        if (
            caller == "claude"
            and decision.decision == "allow"
            and tool_name not in READ_ONLY_FILE_TOOLS
        ):
            # Never auto-approve Claude Code edits: defer to the user's own permission mode.
            return caller, GuardDecision("ask", "Edit allowed by policy; normal permissions apply.")
        return caller, decision
    return caller, GuardDecision("allow", "Tool not restricted by command/file guard.")


def format_response(
    caller: str, result: GuardDecision, event: str = "PreToolUse"
) -> dict[str, Any]:
    if caller == "antigravity":
        # "allow" only passes on to Antigravity's own policy; "auto_approve" skips its prompt.
        decision = "auto_approve" if result.auto_approve else result.decision
        return {"decision": decision, "reason": result.reason}
    if caller == "cursor":
        return {
            "permission": result.decision,
            "user_message": result.reason,
            "agent_message": result.reason,
        }
    if caller == "codex":
        return _codex_response(result, event)
    # Claude Code PreToolUse hookSpecificOutput format.
    if result.decision == "ask" and not result.force_ask:
        return {}
    return {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": result.decision,
            "permissionDecisionReason": result.reason,
        }
    }


def _codex_response(result: GuardDecision, event: str) -> dict[str, Any]:
    """Codex PreToolUse can deny but not ask; PermissionRequest can approve or deny a prompt."""
    if event == "PermissionRequest":
        if result.decision == "deny":
            behavior: dict[str, Any] = {"behavior": "deny", "message": result.reason}
        elif result.auto_approve:
            behavior = {"behavior": "allow"}
        else:
            return {}  # Codex shows its normal approval prompt.
        return {"hookSpecificOutput": {"hookEventName": event, "decision": behavior}}
    if result.decision == "deny":
        return _codex_deny(result.reason)
    if result.decision == "ask" and (result.force_ask or "guardrail" in result.reason.lower()):
        # Codex hooks cannot ask the user, so sensitive actions are handed back to the user.
        return _codex_deny(
            f"{result.reason} Codex cannot ask from a hook: ask the user first or let them "
            "run it themselves."
        )
    return {}


def _codex_deny(reason: str) -> dict[str, Any]:
    return {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": reason,
        }
    }


def main() -> int:
    raw = sys.stdin.read().strip()
    if not raw:
        sys.stdout.write("{}\n")
        return 0
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        sys.stdout.write("{}\n")
        return 0

    if not isinstance(payload, dict):
        sys.stdout.write("{}\n")
        return 0

    agent = sys.argv[1] if len(sys.argv) > 1 else ""
    caller, result = evaluate_payload(payload, agent=agent)
    event = str(payload.get("hook_event_name") or "PreToolUse")
    sys.stdout.write(json.dumps(format_response(caller, result, event)) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
