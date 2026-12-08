"""PostToolUse lifecycle hook for Tailrd (Antigravity, Claude Code, Codex, Cursor / Grok Build).

Reads `.agents/policy.json` (+ optional `.agents/policy.local.json`) and after an
agent edits or writes a file:
1. Auto-formats Python files with Ruff (`ruff format`).
2. Runs Ruff lint, security (`S`), and privacy-boundary (`TID251`) checks on Python files.
3. Validates JSON syntax on edited `.json` files and YAML syntax on `.yaml`/`.yml` files.
4. Scans edited text files for accidentally hardcoded API keys, tokens, or private keys.

Codex passes `codex` as the first argument and sends the whole `apply_patch` text, so every
file the patch touched is checked.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

_HOOKS_DIR = str(Path(__file__).resolve().parent)
if _HOOKS_DIR not in sys.path:
    sys.path.insert(0, _HOOKS_DIR)

from policy import REPO_ROOT, AgentPolicy, SecretPattern, load_policy  # noqa: E402

TEXT_EXTENSIONS = frozenset(
    {
        ".py",
        ".md",
        ".mdc",
        ".txt",
        ".yaml",
        ".yml",
        ".json",
        ".toml",
        ".html",
        ".j2",
        ".css",
        ".js",
        ".sh",
        ".ps1",
        ".cmd",
        ".cfg",
        ".ini",
    }
)

# High-confidence built-in secret patterns (common placeholders are excluded).
BUILTIN_SECRET_PATTERNS: tuple[SecretPattern, ...] = (
    SecretPattern(re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b"), "Possible Google/Gemini API key"),
    SecretPattern(re.compile(r"\bsk-ant-[0-9A-Za-z_-]{20,}\b"), "Possible Anthropic API key"),
    SecretPattern(
        re.compile(
            r"\bsk-(?:proj-)?(?!(?:test|fake|example|dummy|placeholder)\b)[0-9A-Za-z_-]{24,}\b"
        ),
        "Possible OpenAI API key",
    ),
    SecretPattern(
        re.compile(r"\b(?:ghp_[0-9A-Za-z]{36}|github_pat_[0-9A-Za-z_]{20,})\b"),
        "Possible GitHub token",
    ),
    SecretPattern(re.compile(r"\bAKIA[0-9A-Z]{16}\b"), "Possible AWS access key ID"),
    SecretPattern(re.compile(r"\bxox[baprs]-[0-9A-Za-z-]{10,}\b"), "Possible Slack token"),
    SecretPattern(
        re.compile(r"-----BEGIN (?:RSA |EC |DSA |OPENSSH )?PRIVATE KEY-----"),
        "Private key block detected",
    ),
    SecretPattern(
        re.compile(
            r"TAILRD_GMAIL_APP_PASSWORD\s*=\s*['\"]?"
            r"(?!(?:xxxx|your|placeholder|example|test|changeme))"
            r"[a-z]{4}(?:[\s-]?[a-z]{4}){3}['\"]?",
            re.IGNORECASE,
        ),
        "Possible hardcoded Gmail App Password",
    ),
)


def _find_ruff(repo_root: Path = REPO_ROOT) -> str | None:
    for candidate in (
        repo_root / ".venv" / "bin" / "ruff",
        repo_root / ".venv" / "Scripts" / "ruff.exe",
    ):
        if candidate.is_file():
            return str(candidate)
    return shutil.which("ruff")


def scan_for_secrets(
    file_path: Path,
    extra_patterns: tuple[SecretPattern, ...] = (),
) -> list[str]:
    """Scan a text file for accidentally hardcoded secrets or private keys."""
    if file_path.name in {".env.example", ".env.sample", ".env.template"}:
        return []
    if file_path.suffix.lower() not in TEXT_EXTENSIONS:
        return []
    try:
        content = file_path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return []

    patterns = BUILTIN_SECRET_PATTERNS + extra_patterns
    findings: list[str] = []
    for lineno, line in enumerate(content.splitlines(), start=1):
        for spec in patterns:
            if spec.pattern.search(line):
                findings.append(f"Secret scan ({file_path.name}:{lineno}): {spec.label}")
    return findings


def validate_json_file(file_path: Path) -> list[str]:
    """Validate JSON syntax on edited `.json` files."""
    if file_path.suffix.lower() != ".json":
        return []
    try:
        json.loads(file_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        return [f"Invalid JSON ({file_path.name}:{exc.lineno}:{exc.colno}): {exc.msg}"]
    except OSError:
        return []
    return []


def validate_yaml_file(file_path: Path) -> list[str]:
    """Validate YAML syntax on edited `.yaml`/`.yml` files when PyYAML is available."""
    if file_path.suffix.lower() not in {".yaml", ".yml"}:
        return []
    try:
        import yaml
    except ImportError:
        return []
    try:
        yaml.safe_load(file_path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        return [f"Invalid YAML ({file_path.name}): {exc}"]
    except OSError:
        return []
    return []


def run_ruff_on_file(
    file_path: Path,
    repo_root: Path = REPO_ROOT,
    *,
    auto_format: bool = True,
    check_lint: bool = True,
) -> list[str]:
    """Auto-format a Python file and return any Ruff lint/security/TID251 diagnostics."""
    if file_path.suffix.lower() != ".py":
        return []
    ruff_bin = _find_ruff(repo_root)
    if not ruff_bin:
        return []

    findings: list[str] = []
    if auto_format:
        subprocess.run(  # noqa: S603
            [ruff_bin, "format", "--quiet", str(file_path)],
            cwd=str(repo_root),
            capture_output=True,
            text=True,
            check=False,
        )
    if check_lint:
        check = subprocess.run(  # noqa: S603
            [ruff_bin, "check", "--no-fix", str(file_path)],
            cwd=str(repo_root),
            capture_output=True,
            text=True,
            check=False,
        )
        if check.returncode != 0:
            output = (check.stdout or check.stderr).strip()
            if output:
                findings.append(f"Ruff check failed:\n{output}")
    return findings


def check_edited_file(
    file_path: Path,
    repo_root: Path = REPO_ROOT,
    policy: AgentPolicy | None = None,
    *,
    full_checks_outside_repo: bool = False,
) -> list[str]:
    """Run configured formatting, lint/syntax checks, and secret scanning on one edited file.

    Files outside the repository (scratch scripts, temp notes) only get the secret scan: the
    project's format and lint rules do not apply there."""
    if not file_path.is_file():
        return []

    active_policy = policy or load_policy(repo_root)
    pe = active_policy.post_edit

    resolved = file_path.resolve()
    root_resolved = repo_root.resolve()
    try:
        rel = resolved.relative_to(root_resolved)
    except ValueError:
        rel = None

    if rel is not None and any(part in pe.skip_dirs for part in rel.parts):
        return []
    if rel is not None and rel.parts[:2] == ("tests", "golden"):
        return []
    if rel is None and not full_checks_outside_repo:
        if not pe.secret_scan:
            return []
        return scan_for_secrets(resolved, extra_patterns=pe.extra_secret_patterns)

    issues: list[str] = []
    if pe.auto_format_python or pe.ruff_check_python:
        issues.extend(
            run_ruff_on_file(
                resolved,
                repo_root=repo_root,
                auto_format=pe.auto_format_python,
                check_lint=pe.ruff_check_python,
            )
        )
    if pe.validate_json:
        issues.extend(validate_json_file(resolved))
    if pe.validate_yaml:
        issues.extend(validate_yaml_file(resolved))
    if pe.secret_scan:
        issues.extend(scan_for_secrets(resolved, extra_patterns=pe.extra_secret_patterns))
    return issues


def extract_caller_and_path(payload: dict[str, Any]) -> tuple[str, Path | None]:
    if "toolCall" in payload:
        caller = "antigravity"
        args = (payload.get("toolCall") or {}).get("args") or {}
        raw_path = str(args.get("Path", "")).strip()
    elif "tool_name" in payload or "tool_input" in payload:
        caller = "claude"
        args = payload.get("tool_input") or {}
        raw_path = str(
            args.get("file_path", "") or args.get("notebook_path", "") or args.get("path", "")
        ).strip()
    else:
        caller = "cursor"
        raw_path = str(payload.get("file_path", "")).strip()

    if not raw_path:
        return caller, None
    p = Path(raw_path)
    return caller, p if p.is_absolute() else (REPO_ROOT / p)


def codex_patch_targets(payload: dict[str, Any]) -> list[Path]:
    from guard_command import patch_file_paths  # same hooks folder, on sys.path

    args = payload.get("tool_input") or {}
    patch = str(args.get("command", "")) if isinstance(args, dict) else ""
    targets = []
    for raw in patch_file_paths(patch):
        p = Path(raw)
        targets.append(p if p.is_absolute() else REPO_ROOT / p)
    return targets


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

    if len(sys.argv) > 1 and sys.argv[1] == "codex":
        reports = [
            f"Post-edit check found issues in {t.name}:\n" + "\n".join(found)
            for t in codex_patch_targets(payload)
            if (found := check_edited_file(t))
        ]
        if reports:
            # The edit already happened: add the findings as context instead of replacing it.
            context = "File saved. " + "\n\n".join(reports)
            out = {
                "hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": context}
            }
            sys.stdout.write(json.dumps(out) + "\n")
        else:
            sys.stdout.write("{}\n")
        return 0

    caller, target = extract_caller_and_path(payload)
    if target is None:
        sys.stdout.write("{}\n")
        return 0

    issues = check_edited_file(target)
    if not issues:
        sys.stdout.write("{}\n")
        return 0

    report = f"Post-edit check found issues in {target.name}:\n" + "\n".join(issues)
    if caller == "antigravity":
        sys.stdout.write(json.dumps({"overwriteResult": f"File saved. {report}"}) + "\n")
        return 0
    if caller == "cursor":
        sys.stdout.write("{}\n")
        sys.stderr.write(report + "\n")
        return 0

    # Claude Code PostToolUse: exit 2 feeds stderr back to the agent immediately.
    sys.stderr.write(report + "\n")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
