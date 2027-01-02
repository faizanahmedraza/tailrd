# Tailrd Agent Instructions (`AGENTS.md`)

Canonical instructions for AI coding agents and automation assistants working in or operating **Tailrd** — a local-first, privacy-first Python job application studio (`FastAPI` + `Typer` + `Playwright`) that turns one or more master profiles and a job description into tailored, human-sounding DE/EN CVs & cover letters (PDF + DOCX), open-ended portal answers, email drafts, a quick go/no-go & deterministic ATS/fit report, interview prep, read-only Gmail reply tracking, and MCP agent automation.

---

## 1. Job Search & Application Automation (Progressive Disclosure)

When the user asks you to find jobs, or to tailor, submit or track a job application, **read and follow the dedicated skill**: [`.agents/skills/tailor-application/SKILL.md`](./.agents/skills/tailor-application/SKILL.md). Session preferences (search engine, search criteria, review panel, submission mode, uploads, follow-up days) come from `./scripts/hooks/run_python.sh scripts/hooks/policy.py automation` (`.agents/policy.json` merged with the git-ignored `.agents/policy.local.json`).

**Non-negotiable automation rules (always active):**
1. **Zero fabrication:** Never invent experience, employers, degrees, dates, skills, metrics or screening answers. Surface gaps as questions to the user.
2. **Profile-first:** Pick the active Tailrd profile automatically and say which one (`profile_summary` / `tailrd profile summary`, plus `tailrd search prefs`). Reuse everything in it and only ask for missing details. No profile yet: ask the user to create one in the web UI, or to give you their CV so you can import it (`tailrd profile import <file> --yes`).
3. **Humanized, professional tone:** Always let Tailrd's humanizer (`src/assets/humanizer/banned_*.yaml`) and verifier run. Cover letters stay 240–350 words of natural prose (no bullets, no generic AI openers, <=2 em-dashes / 0 preferred), purely DE or EN.
4. **Credits & language scope:** Over MCP the user chooses who writes: Tailrd's own model (API key or Ollama) or you, on their plan and without an API key (`use_writer`, see the skill). Models are always the user's choice. Search for jobs with your own web search by default; use Tailrd's built-in search (`search_jobs` / `tailrd search run`) only when the user allows spending `.env` credits. Ask once whether to search with the user's saved search preferences (`tailrd search prefs`) or to work the criteria out from the profile (`search_criteria`; no saved preferences means the profile). Skip companies already in the tracker (`tracker_check_companies` / `tailrd tracker check`). Follow the limits in the policy (`salary_floor_eur`, `max_german_level`, `max_years_required`, `phd_positions`), and check that the poster is the real employer, not an agency, before any document is made; run the quick go/no-go first (`check_job` / `tailrd job check`, no AI). If the profile lists a second language, ask once whether to include roles in it, and never above the user's level (learning B1 → up to B1/B2, never C1/C2 unless the profile states it). Ask once per session before the 3-reviewer AI panel (`--review` / `review=True`, 3 extra AI calls per language).
   At the start of every apply request (e.g. "apply to 5 jobs"), first finish the unfinished applications (tracker entries still in `draft`: `tracker_list(status="draft")` / `tailrd tracker list --status draft`; jobs read but never turned into documents: `open_jobs` / `tailrd job open`, continued with `tailrd apply --draft <id>`; a pasted job has no link, so find its form from the posting text or a web search for company + role, and ask the user only if nothing matches; oldest first; they count towards the requested number) before searching for or tailoring any new job. Then ask once for the whole batch: one-page resume or full CV (`one_page` / `--one-page`), and, only if the profile stores them (`has_photo` / `has_signature` in `profile_summary`), whether to include the photo and the signature (`photo` / `signature`, `--photo/--signature`). Fixed answers in `cv_format` / `include_photo` / `include_signature` skip the question; a posting that asks for no photo never gets one. In the same message ask about the gaps of **all** jobs in the batch: read every job first, merge repeated skills, at most 10 questions, suggestions only from the profile, and no document before the user has replied (skill, "One question round").
5. **Portal filling & submission:** Tailrd itself never submits. Read the finished CV and letter from start to end before sending; a letter marked `needs_edit` is never sent, write it again (`rewrite_cover_letter` / `tailrd job letter <id>`). A browser-capable agent fills the portal from `tailrd profile portal-fields --json`, uploads the tailored CV/letter PDFs and the additional documents the portal or posting requests (matched by what each file is; permits/IDs only when explicitly requested; report what went where), staged with `tailrd tracker stage-files <app_id>` (on by default; `allow_file_uploads: false` turns it off), then cleans them with `tailrd tracker stage-files --clean`. Ask once which mode the user wants unless preset: **`review`** waits for explicit approval before Submit; **`autopilot`** submits on its own. Every open question on the form ("Why us?", "What have you built?"), optional ones included, is answered with Tailrd's application answers (`list_application_answers`, then `write_application_answer` / `tailrd job answer`) and filled in, never left empty; ask the user in chat for what the profile and saved answers do not hold, and wait for their review of these answers before Submit, in `autopilot` too. Otherwise both pause **only** for logins/2FA, CAPTCHAs/anti-bot checks (never bypass) or required questions the profile cannot answer (never fabricate). A pause is a hand-over, not a give-up: fill everything else, leave the tab open on that step, tell the user exactly what to do, move on to the next application meanwhile, and come back to finish (and submit) once they say it is done.
6. **Track everything:** Mark every submitted application `applied` (`tracker_set_status` / `tailrd tracker set <id> applied`), which sets a follow-up reminder, and tell the user the date. Record the job link, where it was found, the salary given and the files sent with it, and the form answers exactly as sent (`record_sent_answers` / `tailrd tracker sent-answers`). Follow-up, thank-you and cold emails are only drafted (`draft_email` / `tailrd tracker email`); the user sends them.
7. **Privacy & consent:** Never read or echo `.env` (API keys / Gmail App Password) or raw `data/`/`output/` files directly; interact through Tailrd CLI/MCP tools only. Contact details from `portal-fields` go into the employer's form only. Keep `GuardedLlmClient` and MCP outputs strictly PII-free. Ask explicit consent before saving new answers to the user's profile. Never run `tailrd backup` automatically — always ask the user for explicit confirmation and the destination path first (backup ZIPs are unencrypted and hold personal data).

---

## 2. Repository Architecture

Single local process (`127.0.0.1:8000`): FastAPI serves the JSON API and Jinja2 UI; the Typer CLI and optional MCP server call the same service layer.

```text
src/
  tailrd/                 Python package (mypy --strict)
    api/                  FastAPI routes & security/CSRF middleware
    cli*.py               Typer CLI entry points
    pipeline.py           Single orchestrator (intake -> gaps -> generate -> render -> score -> write)
    apply.py              High-level apply helpers
    config.py             pydantic-settings config (.env + defaults)
    errors.py             TailrdError taxonomy (user_message + log detail)
    profile/              CV parsing, profile store, diffs, answers, photo/signature assets
    jd/                   SSRF-guarded URL fetcher, JD extractor, job ID slugger
    gaps/                 Deterministic requirement-vs-profile gap detector & questions
    generate/             cv_writer, letter_writer, humanizer, verifier, page fitter
    lang/                 Leaf module: language detection, labels, dates, DE/EN closings
    llm/                  GuardedLlmClient, adapters, retries, allow-list payload.py, versioned prompts/
    render/               Data-driven template engine, Playwright Chromium PDF, DOCX, font embedding
    scoring/              Deterministic ATS scorer, recommendation, keyword match, interview chance, prep, report
    output/               Safe path sanitization & atomic archive/root writes
    tracker/              SQLite application tracker (data/tailrd.db)
    mail/                 Read-only IMAP Gmail scanner (DE/EN rules, never sent to LLM)
    search/               Optional keyless boards & verified remote-AI job search
    mcp_server/           Optional [mcp] stdio server with privacy output guard
    rag/                  Optional [rag] local vector/keyword search over user facts
    graph/                Optional [graph] LangGraph resumable workflow
    review/               Built-in + optional [crew] 3-reviewer second-opinion panel
    models/               Leaf module: Pydantic v2 models (extra="forbid")
  templates/              Data-driven document layouts (cv/*, letter/*) — manifest.json + HTML/CSS
  web/                    Web UI Jinja2 templates & static assets (separate from src/templates/)
  assets/                 Embedded fonts + humanizer banned-phrase YAML lists
tests/                    unit/, integration/, golden/, fixtures/ (synthetic people ONLY)
docs/                     Source of truth: PRD.md, Architecture.md, Rules.md, Design.md, Tasks.md, Memory.md
scripts/                  check.sh, check.ps1, scripts/hooks/ (policy-driven guardrails)
samples/                  Synthetic sample profile & DE/EN JDs for demos
```

### Architectural Invariants
- **Dependency direction:** `api` / `cli` / `mcp_server` → `pipeline` → domain modules → `models` / `errors`. Domain modules never import `api` or `cli`. `lang/` and `models/` are leaf modules.
- **One privacy boundary:** Every LLM call (including MCP, LangGraph, CrewAI) MUST go through `tailrd.llm` (`GuardedLlmClient`) with `llm/payload.py`. Direct provider/framework LLM imports are banned by Ruff `TID251`.
- **Deterministic scoring & verification:** Scores are plain Python code. Every generated CV and cover letter passes `generate/verifier.py` before rendering.
- **Data-driven layouts:** Adding a layout under `src/templates/` requires no Python changes.

---

## 3. Exact Build, Setup & Verification Commands

### Setup
```bash
# Linux / macOS
python3 -m venv .venv && .venv/bin/python -m pip install -e ".[dev]"
cp .env.example .env && .venv/bin/python -m playwright install chromium && .venv/bin/tailrd doctor
```
Optional extras: `.venv/bin/python -m pip install -e ".[mcp,rag,graph]"` (add `crew` for CrewAI; Python 3.11 to 3.13).

### Full Quality Check (Run Before Finishing Any Code Change)
```bash
./scripts/check.sh          # Linux / macOS (ruff check, ruff format --check, mypy src, pytest)
.\scripts\check.ps1         # Windows PowerShell
```

### Individual Safe Commands
```bash
.venv/bin/ruff check src tests scripts
.venv/bin/ruff format --check src tests scripts
.venv/bin/mypy src
.venv/bin/pytest -n auto --maxprocesses 16 --dist worksteal   # full suite in parallel (about 2 minutes); before a release
.venv/bin/pytest tests/unit/test_profiles.py   # while working: only the tests of what you changed
.venv/bin/pytest tests/golden --update-golden   # Intentional layout changes only; review diff
.venv/bin/tailrd doctor
.venv/bin/pip-audit
```

---

## 4. Coding, Security & Git Conventions

- **Python 3.11+**, `mypy --strict` clean on `src/`, no `Any` without a one-line justification comment; Pydantic v2 with `extra="forbid"`.
- **Ruff** (`line-length = 100`, rules `E, F, I, B, UP, SIM, N, S, PTH, RUF, TID`).
- **Errors:** Subclass `TailrdError` (`user_message` + log `detail`). Catch specific exceptions; never `except Exception: pass`.
- **Prompts:** Versioned files in `src/tailrd/llm/prompts/`, never inline strings.
- **Security & privacy:** Bind UI to `127.0.0.1`; CSRF on mutating routes; Jinja2 autoescape on (no `|safe` on user strings); never log PII/keys/JD text at `INFO+`; photo, signature, name, contact, birth data, nationality, and marital status never enter LLM payloads or MCP outputs; tests use synthetic fixtures, `FakeLlmClient`, and `no_network`.
- **Windows:** ASCII console/log strings; UTF-8 file I/O.
- **Docs & Git:** Keep `docs/` (`Tasks.md`, `Memory.md`) in sync. Allowed push branches (`.githooks/pre-push`): `main`, `dev-*`, `fix-*`, `feat-*`, `release-*`, `chore-*`, `ai-*`. Conventional Commits, imperative, <=72 chars.

---

## 5. Off-Limits Directories & Files

| Path | Policy |
|------|--------|
| `.env` (and `.env.*` except `.env.example`) | **Strictly off-limits.** Contains API keys and Gmail App Password. |
| `data/` | **Strictly off-limits** to direct agent access. Contains real user profiles, CVs, photos, signatures, `tailrd.db`, drafts, logs. Use `tailrd` CLI / MCP only. |
| `output/` | **Off-limits** for reading PII or committing. |
| `.venv/`, `.mypy_cache/`, `.ruff_cache/`, `.pytest_cache/`, `.hypothesis/` | **Do not edit.** |
| `.claude/settings.local.json`, `.agents/policy.local.json` | Git-ignored machine-local overrides. |

---

## 6. Guardrails, Policy & Multi-Agent Config

- **Declarative policy:** `.agents/policy.json` (customize locally via git-ignored `.agents/policy.local.json`).
- **Lifecycle hooks:** `scripts/hooks/guard_command.py` (`PreToolUse`) & `scripts/hooks/post_edit_check.py` (`PostToolUse`: Ruff format + lint/`TID251` + JSON/YAML validation + secret scan).
- **Tool configs:** `.agents/hooks.json` + `.geminiignore` (Antigravity/Gemini), `.claude/settings.json` (Claude Code), `.codex/hooks.json` + `.codex/config.toml` (Codex; reads `AGENTS.md` natively), `.cursor/hooks.json` + `.cursor/rules/tailrd.mdc` + `.cursorignore` (Cursor; Grok Build's Agents Window uses the same hooks), `.github/copilot-instructions.md` (Copilot). Muse Code reads `AGENTS.md`.
- **MCP server configs:** `.mcp.json` (Claude Code), `.codex/config.toml` (Codex), `.cursor/mcp.json` (Cursor), `.vscode/mcp.json` (VS Code / Copilot) start `tailrd` via `scripts/hooks/run_mcp.sh` (needs `pip install -e ".[mcp]"`) and the Playwright browser `playwright` via `scripts/hooks/run_browser.mjs` (needs Node.js) for portal filling. `TAILRD_PROFILE=<id>` fixes a session to one profile with its own browser logins.
