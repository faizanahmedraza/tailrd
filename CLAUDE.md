# CLAUDE.md

@AGENTS.md

## Claude Code Notes

- Project-wide command allowlists, denylists, off-limits path blocks (`.env`, `data/**`, `output/**`), and lifecycle hooks live in `.claude/settings.json` backed by `.agents/policy.json`.
- Put machine-specific overrides in `.claude/settings.local.json` or `.agents/policy.local.json` (both git-ignored).
- Use the `/tailor-application` skill (`.claude/skills/tailor-application/SKILL.md`) when automating a job application.
- Project-level MCP config is pre-wired in `.mcp.json` (requires `pip install -e ".[mcp]"`). You can also register globally via:
  ```bash
  claude mcp add tailrd -- bash -c "cd $(pwd) && exec .venv/bin/tailrd mcp"
  ```
- Before finishing any code change, run `./scripts/check.sh` (or `.\scripts\check.ps1` on Windows).
