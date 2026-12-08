# GEMINI.md

Follow [AGENTS.md](./AGENTS.md) as the canonical guide for architecture, commands, coding/security rules, and off-limits paths (`.env`, `data/`, `output/`).

## Antigravity / Gemini Notes

- **Job-application skill:** Load `.agents/skills/tailor-application/SKILL.md` when automating CV/cover-letter tailoring for a job post.
- **Policy & hooks:** `.agents/policy.json` (plus optional git-ignored `.agents/policy.local.json`) drives `.agents/hooks.json`:
  - `PreToolUse` (`scripts/hooks/guard_command.py`): allowlists safe read/test commands, blocks destructive commands and `.env`/`data/`/`output/` access, and requires confirmation before editing guardrail configs.
  - `PostToolUse` (`scripts/hooks/post_edit_check.py`): auto-formats Python with Ruff, checks lint/security/`TID251`, validates JSON/YAML, and scans for leaked secrets.
- **Indexing exclusions:** `.geminiignore` excludes secrets, user data, and generated outputs.
- **Verify before finishing:** Run `./scripts/check.sh` (Linux/macOS) or `.\scripts\check.ps1` (Windows).
