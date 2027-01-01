# GitHub Copilot Instructions

Follow [AGENTS.md](../AGENTS.md) as the single source of truth for repository architecture, build/test commands, coding conventions, and off-limits paths.

## Critical Reminders
- **Off-limits:** Never read, print, modify, copy into fixtures, or commit `.env`, `data/`, `output/`, or `*.local.json`.
- **Single privacy boundary:** All LLM calls must go through `tailrd.llm` (`GuardedLlmClient`); direct provider or framework LLM imports are banned by Ruff `TID251`.
- **Job-application automation:** When finding jobs or tailoring, submitting or tracking an application for a user, load and follow `.agents/skills/tailor-application/SKILL.md` (own web search by default with no `.env` credits unless allowed, skip companies already in the tracker, zero fabrication, DE/EN purity, humanized tone, explicit save consent, every open form question filled with Tailrd's application answers and reviewed by the user before Submit, review or autopilot submission with hand-overs for logins/CAPTCHAs/missing answers (fill the rest, keep the tab open, continue after "done"), log every submission with a follow-up).
- **Verify before finishing:** Run `./scripts/check.sh` (Linux/macOS) or `.\scripts\check.ps1` (Windows).
