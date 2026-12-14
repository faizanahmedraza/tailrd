# Tailrd

Your application, fitted to every job. Tailrd is a local-first app: you keep one profile, paste a job description (or give a link), and it writes a tailored, human-sounding CV and cover letter as PDFs, plus a job-fit analysis (ATS score, apply recommendation, interview chance, next steps, interview prep).

It never invents experience, degrees or numbers. Whatever it cannot support from your profile becomes a question to you. Your photo, signature and contact details are never sent to an AI model.

## What you need

- Python 3.11 or newer
- Windows PowerShell, macOS or Linux
- An API key for one model provider (Gemini, OpenAI, Anthropic) or a local Ollama. Without any model the app still works, it writes from your own wording and a plain template letter.

## Setup

Windows PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
Copy-Item .env.example .env      # then edit .env
.\.venv\Scripts\python.exe -m playwright install chromium
.\.venv\Scripts\tailrd.exe doctor
```

macOS and Linux:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -e ".[dev]"
cp .env.example .env             # then edit .env
.venv/bin/python -m playwright install chromium
.venv/bin/tailrd doctor
```

Notes:

- `pyproject.toml` is the source of truth for dependencies. `requirements.txt` (runtime) and `requirements-dev.txt` (tests and tools) mirror it for tools that expect those files; install the app itself with `pip install -e .`.
- Put the API key in `.env` only. Never paste it into chat or commit it. Gemini keys come from Google AI Studio (a Google AI Pro subscription does not include API access).
- Behind a corporate proxy, set `HTTPS_PROXY` before `playwright install`, and `TAILRD_HTTP_PROXY` in `.env` for model calls.
- `tailrd doctor` checks Python, fonts, the PDF renderer and the model settings.

## Try the demo

The demo uses a made-up profile (`samples/profile.sample.json`) and the sample job (`samples/jd_de.txt`, German; `--english` uses `samples/jd_en.txt`). It writes both a German and an English set to `output/demo/` and prints the report. Your own data is not touched.

```powershell
.\.venv\Scripts\tailrd.exe demo            # uses the model from .env
.\.venv\Scripts\tailrd.exe demo --no-ai    # no model needed
```

## Use it

Web interface:

```powershell
.\.venv\Scripts\tailrd.exe serve      # http://127.0.0.1:8000  (macOS and Linux: .venv/bin/tailrd serve)
```

New here? Press **Take the tour** on the Home page (also in the footer of every page) for a two-minute walk through the app.

1. **Profile**: import your CV (PDF, DOCX or text) or paste it, review what was read, then fix or add anything. Upload a photo and a signature (JPEG or PNG, optional) on the same page. Keep several profiles (for example one per kind of job) and switch between them under "Manage profiles"; the selected profile is used for every application. When you import again, Tailrd asks whether to update the current profile or save the import as a new one.
2. **New job**: paste the job text or a link. Tailrd shows what the job asks for and asks short questions about gaps. Skip any question you cannot answer truthfully. If an AI model is available, "Suggest options with AI" adds up to three answer options per question, built only from facts already in your profile; pick one or write your own (questions are collapsed, open one to answer). The job is saved as a **draft** at once: leave to edit your profile or settings, and resume it from the Home or New job page later (even after a restart). Reading the same job again continues its draft, and the four steps at the top link back to every level you reached.
3. **Options**: language (same as the job, German, English or both), CV layout, photo and signature, place and date, optional personal details, "Keep the CV on one page", and a preview of exactly what is sent to the model. Without the one-page choice the CV can run as long as it needs; with it, Tailrd shrinks the type and drops the least relevant items, and stops with a message if it still does not fit, so you can shorten your profile. The cover letter always tries one page and uses a second only when it must. Editable Word files are created by default.
4. **Report**: the PDFs, the fit analysis, a short next-steps list and interview preparation. Every job is one entry in **Applications** (search, filter by status, sort by any column, pages; rows open to edit status, reminder and note; Continue for drafts and Delete with confirmation in the Actions column); generating the same job again updates that entry instead of adding one.

Command line:

```powershell
tailrd profile import my_cv.pdf               # read and confirm your active profile
tailrd profile list                           # your profiles (* = active)
tailrd profile use data-roles                 # switch the active profile
tailrd profile new "Data roles" --copy        # add a profile, optionally a copy of the active one
tailrd job analyse samples\jd_de.txt          # read a job and answer questions
tailrd apply samples\jd_de.txt --lang both    # CV, letter and report in one go
tailrd apply --url https://example.com/job --lang en --layout ats_safe --no-photo
tailrd tracker list                           # your applications
tailrd tracker set 3 applied --note "sent by email" --follow-up 2026-11-20
tailrd tracker due                            # follow-ups that are due
tailrd tracker export --out applications.csv
tailrd tracker diff 3 5 --lang en             # what changed between two CVs
tailrd apply samples\jd_en.txt --no-docx      # PDFs only (Word files are on by default)
tailrd apply samples\jd_en.txt --one-page     # keep the CV on one page or stop with an error
tailrd search save --role "AI Engineer" --location Berlin --remote hybrid
tailrd search run                             # remote AI + verified results (requires remote AI enabled in Settings)
tailrd apply samples\jd_en.txt --cv-mode strict  # copy of the profile, no AI for the CV
tailrd profile import scan.pdf --ocr          # scanned CV, read locally with Tesseract
```

`tailrd apply --help` lists all options (`--place`, `--date`, `--personal birth_date`, `--interests`, `--attach`, `--start-date`, `--docx/--no-docx`, `--cv-only`, `--one-page`, `--show-payload`, `--yes`).

## Where files go

```text
output/<Company>/CV_<FullName>[_DE|_EN].pdf|.docx           to apply with, replaced by each run for this company
output/<Company>/CoverLetter_<FullName>[_DE|_EN].pdf|.docx
output/<Company>/<Role>[_<JobID>]/                 this job: PDFs, analysis.md, job text, rewritten by each run
data/profile/  (data/profiles/<name>/ for more)   each profile: CV data, answers, photo and signature
data/tailrd.db                                     application tracker
data/drafts/                                       jobs you started but have not generated yet
```

`data/` and `output/` are ignored by git. When running in WSL you can set an output destination under Settings (`TAILRD_LINK_DIR`, for example `/mnt/c/Users/you/Documents/Applications`). Tailrd then writes directly there instead of local `output/`, automatically syncs any existing files from local `output/` over, and cleans local `output/`; clearing the setting switches back to `output/`.

## Layouts

| Layout | Use it for |
|--------|------------|
| `lebenslauf_de` | German-style CV, photo and signature optional |
| `international_en` | English CV, most relevant experience first, no photo by default |
| `ats_safe` | Strict online portals: no images, no tables, plain text |
| `modern_two_column` | Modern look with a sidebar for contact, skills and languages; photo optional |
| `academic_compact` | Dense, chronological, up to three pages |
| `executive_banner` | Colour banner with your name, then one clean column; photo optional |
| `dark_sidebar` | Dark left column for contact, skills and languages; photo optional |
| `minimal_centered` | Airy, centered name and thin lines, chronological |

Cover letters have four layouts: `din5008_de` (German, with fold marks), `standard_en` (English), and `modern_letter` and `minimal_letter` (both languages). Pick one on the options page, set a default under Settings, or use `tailrd apply --letter-layout`. The layout lists are collapsed until you open them. New layouts are folders under `src/templates/` with a manifest; no code change is needed. Word versions (`--no-docx` or the checkbox on the options page turn them off) follow the chosen layout, including photo and signature (the ATS-Safe layout has none), and carry their font inside the file.

## Privacy

- Sent to the model: your work history, education, skills, your answers, the job text. Photo, signature, name, contact details, birth date, birth place, nationality and marital status are never sent: they are not part of what is put together for the model. As a second check, the app stops any request that contains your name, email, phone number, street, birth date or the photo and signature file names.
- Birth date, nationality, marital status and birth place stay off the CV unless you tick them for an application.
- With a remote provider the sent text goes over the internet. Choose Ollama to stay fully local. The options page shows the exact payload before anything is sent.

## Working offline with Ollama

Install [Ollama](https://ollama.com), run `ollama pull qwen3:14b`, then set `TAILRD_LLM_PROVIDER=ollama` in `.env` (or on the Settings page, which lists the installed models). `tailrd doctor` checks that Ollama is running and the models exist. Everything then runs on this computer, including PDF rendering. A remote Ollama server (`TAILRD_LLM_BASE_URL` not pointing at localhost) is shown as remote.

Scanned CVs: install [Tesseract](https://github.com/tesseract-ocr/tesseract) with German and English data and tick "My PDF is a scan" (or use `--ocr`). The page images stay on this computer.

## Optional AI integrations

Four optional parts, each a separate install. Without them Tailrd works as before; `tailrd doctor` shows which are installed and what each one uses. In every one of them, model calls still go through Tailrd's privacy guard (your name, contact details, birth data, photo and signature are never sent), generated text is still fact-checked, and the scores stay the same.

| Extra | Install | What you get |
|---|---|---|
| `mcp` | `pip install -e ".[mcp]"` | Use Tailrd from Claude Desktop, Claude Code or another MCP client (below) |
| `rag` | `pip install -e ".[rag]"` | Search over your own facts: a small local model gets the facts that matter for the job; earlier answers and similar applications are offered |
| `graph` | `pip install -e ".[graph]"` | The run as a LangGraph graph; the job flow can be resumed from another process (`tailrd graph` shows it) |
| `crew` | `pip install -e ".[crew]"` in a **separate** environment | The review panel runs as a CrewAI crew |

Several at once: `pip install -e ".[mcp,rag,graph]"`. `crew` cannot be installed together with `mcp` yet (CrewAI needs an older MCP library and an older pydantic), and CrewAI supports Python 3.10 to 3.13. The review panel does not need it: without CrewAI it uses a built-in engine with the same reviewers.

**Search over your facts (`rag`).** Keyword search always works. With [Ollama](https://ollama.com) running, also run `ollama pull bge-m3` for meaning-based search (German and English). `tailrd rag status` shows the mode, `tailrd rag rebuild` rebuilds the index. When the model's context is small, the CV and letter get the most relevant facts; the report says how many detail lines were not sent, and "Show exactly what is sent" shows the same subset. Set `TAILRD_RAG_BUDGET_CHARS` to choose the size yourself.

**Second opinions (review panel).** Tick "Also ask three AI reviewers" on the options page, or use `tailrd apply --review`. A recruiter, a hiring manager and an ATS reviewer comment on the finished documents (about 3 extra AI calls per language). Their notes appear under "Second opinions (AI, not scored)". They never change a score or your documents, and proposed wording is shown only if it passes the fact check. `TAILRD_REVIEW_PANEL=true` makes it the default.

### Use Tailrd from an MCP client

Install the `mcp` extra (`pip install -e ".[mcp]"`), set up Tailrd as usual (profile imported, AI model in `.env`), then open the repo in a supported client or register it globally. Project-level MCP configs are already included in `.mcp.json` (Claude Code and portable clients), `.cursor/mcp.json` (Cursor) and `.vscode/mcp.json` (VS Code / GitHub Copilot) using `scripts/hooks/run_mcp.sh` (switch to `scripts/hooks/run_mcp.cmd` on native Windows without Git Bash/WSL). For global setups, Tailrd reads `.env` and `data/` from its own folder, so the command changes into that folder first — replace `/home/you/tailrd` with your Tailrd folder.

The client's AI model only orchestrates: Tailrd's own configured model writes the documents. Tool results pass the same privacy filter as AI requests, so the client never sees your name, contact details, birth data, photo or signature. Saving an answer to your profile asks you to confirm first; clients that cannot ask keep the answer for that job only. There are no delete tools.

**Claude Code** (macOS and Linux):

```bash
claude mcp add tailrd -- bash -c "cd /home/you/tailrd && exec .venv/bin/tailrd mcp"
```

**Claude Desktop** on macOS or Linux: add this to `claude_desktop_config.json` (macOS: `~/Library/Application Support/Claude/`), then restart Claude Desktop:

```json
{
  "mcpServers": {
    "tailrd": {
      "command": "bash",
      "args": ["-c", "cd /home/you/tailrd && exec .venv/bin/tailrd mcp"]
    }
  }
}
```

**Claude Desktop on Windows with Tailrd in WSL**: in `%APPDATA%\Claude\claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "tailrd": {
      "command": "wsl.exe",
      "args": ["--cd", "/home/you/tailrd", "-e", "/home/you/tailrd/.venv/bin/tailrd", "mcp"]
    }
  }
}
```

Add `"-d", "Ubuntu"` at the start of `args` if Tailrd is not in your default WSL distribution. With Tailrd installed on Windows itself, use `"command": "cmd.exe"` and `"args": ["/c", "cd /d C:\\path\\to\\tailrd && .venv\\Scripts\\tailrd.exe mcp"]`.

Then ask, for example: "Use Tailrd to tailor my CV for this job: <link or text>". The `tailor_for_job` prompt walks through the steps: analyse the job, answer the questions, preview what is sent, generate. Other tools: fit report, tracker (list, due follow-ups, set status), layouts, and job search when it is enabled in Settings.

## Automate with AI coding agents

This repository ships ready-to-use agent instructions, skills, MCP configs and safety guardrails so you can run Tailrd from **Claude Code**, **OpenAI Codex**, **Antigravity (`agy`) & Gemini CLI**, **Cursor**, **GitHub Copilot / Copilot CLI**, **Grok Build**, or **Muse Code**.

### Quick start: apply for jobs with an AI agent

1. **Install Tailrd** as in [Setup](#setup), plus the agent connection:
   `pip install -e ".[mcp]"` (inside `.venv`). Install [Node.js](https://nodejs.org) so the agent
   can use a browser for job portals.
2. **Create your profile** (once). Either open the web UI with `tailrd serve` and go to
   http://127.0.0.1:8000, or import your CV: `tailrd profile import my_cv.pdf --yes`. Add
   certificates or transcripts you want uploaded too: `tailrd profile docs --add transcript.pdf`.
   No profile yet? The agent will ask you for your CV and import it for you.
3. **Optional: fix your choices** so the agent doesn't ask: copy the template
   (`cp .agents/policy.local.example.json .agents/policy.local.json`) and change the values.
   Each option has a note next to it explaining what it does; the copy is git-ignored.
4. **Open the Tailrd folder in your agent** and do its one-time step:

   | Agent | How to start | One-time step |
   |---|---|---|
   | **Claude Code** | `cd tailrd` then `claude` | Approve the project MCP servers `tailrd` and `playwright` when asked |
   | **Codex** | `cd tailrd` then `codex` | Trust the project, then type `/hooks` and trust the Tailrd hooks (again after they change) |
   | **Cursor** | Open the folder | Trust the workspace and turn on the `tailrd` and `playwright` servers under Settings → MCP |
   | **Antigravity** | Open the folder in the IDE, or `agy` in it | Add `tailrd` and `playwright` to `~/.gemini/config/mcp_config.json` ([example](#browser-automation-with-playwright-mcp)) |
   | **Grok Build** | Open the folder in the Agents Window | Trust the workspace; add the two servers from `.cursor/mcp.json` if they are not picked up |
   | **Copilot (VS Code)** | Open the folder, Copilot Chat in Agent mode | Start the `tailrd` and `playwright` servers from `.vscode/mcp.json` |
   | **Copilot CLI, Muse Code** | Start it in the folder | Add the `tailrd` and `playwright` servers in its MCP settings |

5. **Ask in plain words**, for example:
   - *"Find 5 data analyst jobs in Berlin or remote that fit my Tailrd profile."*
   - *"Tailor my CV and cover letter for <job link> and apply. Let me review before you submit."*
   - *"Which applications need a follow-up?"*
6. **Answer its questions.** It asks only for what your profile doesn't say, once about roles in
   your second language and the 3-reviewer panel, and once whether to submit or wait for you.
   Each time you ask it to apply (one job or a batch like "apply to 5 jobs"), it asks once:
   one-page resume or full CV, and, if your profile has them, photo and signature yes or no.
   For logins, CAPTCHAs and questions it can't answer truthfully, it fills everything else,
   leaves that tab open for you and moves on to the next job. At the end it lists the open
   tabs: do just those steps, reply "done", and it goes back, finishes and submits each one.
   The agent does every file upload itself: its browser blocks file dialogs for you, so if a
   portal wants an extra file, add it with `tailrd profile docs --add <file>` and tell the agent.
   Keep the session open until then (closing it closes the Playwright browser).
7. **Follow up.** Every submitted application is in the tracker (`tailrd tracker list`, or
   Applications in the web UI) with a reminder after 7 days: `tailrd tracker due`.

**How safe each agent is:** Claude Code, Codex, Cursor, Antigravity and Grok Build's Agents
Window run Tailrd's hooks, which block `.env`, `data/`, `output/` and destructive commands
whatever the AI decides. Copilot and Muse Code only get the instructions, so prefer `review`
mode there. Hooks run `scripts/hooks/*.sh`: on Windows use WSL (or Git Bash for Claude Code).
In Claude Code the browser and Tailrd tools are pre-approved except `search_jobs`, which spends
your `.env` credits. Codex cannot ask from a hook, so it refuses edits to guardrail files and
tells you to make them yourself.

### How the automation works

1. **Profile-first job search without spending credits:** The agent picks your active Tailrd profile and tells you which one (no profile yet: create one in the web UI or hand the agent your CV to import). It reuses every fact in the privacy-filtered summary (`profile_summary` / `tailrd profile summary` + `tailrd search prefs`) and only asks for what is missing. It searches with **its own web search** by default and uses Tailrd's built-in search (which spends `.env` credits) only if you allow it. Companies already in your tracker are skipped (`tailrd tracker check` / MCP `tracker_check_companies`, which ignores case and legal forms like GmbH or Inc.). If your profile lists a second language (e.g. German A2, learning B1) it asks once whether to include roles in it, never above your level (up to B1/B2, never C1/C2). It asks once per session before the optional **3-reviewer AI panel** (`--review`, 3 extra AI calls per language).
2. **Truthful, humanized tailoring:** The agent passes your chosen job URL or description into Tailrd (`tailrd mcp` or `.venv/bin/tailrd`), surfaces any gap questions to you (never inventing facts), asks consent before saving new answers to your profile, and generates ATS-ready, human-sounding DE/EN PDF + DOCX documents plus a fit report and interview prep.
3. **Portal filling, uploads and submission (`review` or `autopilot`):** Tailrd itself never submits forms. A browser-capable agent fills the portal from `tailrd profile portal-fields --json`, stages and uploads your tailored CV, cover letter and matching **additional documents** (`tailrd profile docs --add <file>` or `TAILRD_EXTRA_DOCS_DIR` in Settings) with `tailrd tracker stage-files <id>`, then removes the staged copies. It asks once whether you want to **review** before Submit or let it submit on **autopilot**; both pause only for logins/2FA, CAPTCHAs/anti-bot checks or required questions your profile cannot answer. It then leaves that tab open with everything else filled, tells you what to do, and continues after you reply "done".
4. **Everything tracked:** Each submitted application is marked `applied` in the tracker, which sets a follow-up reminder (7 days by default).

Set fixed preferences (search engine, search criteria, review panel, submission mode, uploads, resume or CV (`cv_format`), photo and signature (`include_photo`, `include_signature`), follow-up days) in the git-ignored `.agents/policy.local.json`, for example `{"automation": {"submission_mode": "review", "review_panel": "off"}}`. Agents read the merged values with `./scripts/hooks/run_python.sh scripts/hooks/policy.py automation`; the hard stops cannot be switched off.

### Guardrails, skills and agent files included

| Area | Files | What it does |
|---|---|---|
| **Instructions** | `AGENTS.md`, `CLAUDE.md`, `GEMINI.md`, `.github/copilot-instructions.md`, `.cursor/rules/tailrd.mdc` | Shared repo architecture, exact build/test commands, coding conventions, privacy boundary and off-limits paths |
| **Job-tailoring skill** | `.agents/skills/tailor-application/SKILL.md`, `.claude/skills/tailor-application/SKILL.md` | On-demand playbook: profile check, credit-free job search, tracker de-duplication, language scope, gap Q&A, layouts, portal filling, review/autopilot submit and tracking |
| **Plug-and-play MCP** | `.mcp.json` (Claude Code), `.codex/config.toml` (Codex), `.cursor/mcp.json`, `.vscode/mcp.json`, `scripts/hooks/run_mcp.sh` / `.cmd` | Auto-starts `tailrd mcp` from the repo root plus the local Playwright browser (`playwright`, needs Node.js) for portal filling, with zero hardcoded user paths |
| **Policy & lifecycle hooks** | `.agents/policy.json`, `.agents/hooks.json` (Antigravity), `.claude/settings.json` (Claude Code), `.codex/hooks.json` (Codex), `.cursor/hooks.json` (Cursor and Grok Build's Agents Window), `scripts/hooks/guard_command.py`, `scripts/hooks/post_edit_check.py` | Allows safe read/test commands, blocks destructive commands and direct reads/writes to `.env`, `data/` and `output/`, requires confirmation to edit guardrails (Claude Code edits always follow your own permission mode), auto-formats Python with Ruff, enforces `TID251` (`GuardedLlmClient`), validates JSON/YAML, and scans for leaked API keys |
| **Privacy index ignores** | `.cursorignore`, `.geminiignore` | Keeps `.env`, `data/` and `output/` (except `output/demo/`) out of IDE/agent semantic indexes |

To customize allowed commands or post-edit checks locally without modifying tracked files, add overrides in git-ignored `.agents/policy.local.json` (or `.claude/settings.local.json` for Claude Code).

### Browser automation with Playwright MCP

**Claude in Chrome first:** if Claude Code runs on native Windows, macOS or Linux with the [Claude in Chrome](https://code.claude.com/docs/en/chrome) extension (`claude --chrome`, or `/chrome` → "Enabled by default"), the agent uses your own Chrome and its saved logins instead of Playwright. Chrome integration is not supported when Claude Code runs in WSL, so on WSL the agent uses Playwright, whose window appears on your Windows desktop.

Tailrd intentionally never submits forms on its own. The project MCP configs for Claude Code, Codex, Cursor and VS Code already start Microsoft's official local `@playwright/mcp` as `playwright` (needs Node.js; uploads stay limited to the project folder, where `tailrd tracker stage-files` puts the files). For Antigravity, or to keep portal logins in a dedicated browser profile, register it yourself:

```json
{
  "mcpServers": {
    "tailrd": {
      "command": "/path/to/tailrd/scripts/hooks/run_mcp.sh",
      "args": []
    },
    "playwright": {
      "command": "npx",
      "args": [
        "-y",
        "@playwright/mcp@latest",
        "--browser",
        "chromium",
        "--user-data-dir",
        "/home/you/.cache/tailrd-playwright-profile",
        "--config",
        "/path/to/tailrd/.agents/playwright-mcp.json"
      ]
    }
  }
}
```

- **Why this setup:** 100% local (matches Tailrd's privacy-first architecture), uses Playwright's bundled Chromium (`--browser chromium`, no system Chrome or `DevToolsActivePort` required), and isolates job-portal logins in a dedicated `--user-data-dir` separate from your personal browser cookies.
- **For Antigravity IDE / `agy`:** Place this in `~/.gemini/config/mcp_config.json` (or **Additional Options `...` → MCP Servers**). If you install Node via `nvm`, use the full path to `npx` (e.g. `~/.nvm/versions/node/<ver>/bin/npx`) and include its `bin` folder in `env.PATH`.
- **Watch the browser live on WSL2:** WSLg shows Linux windows on the Windows desktop only when the MCP process gets the display variables. Add `"DISPLAY": ":0"` and `"WAYLAND_DISPLAY": "wayland-0"` to the `playwright` server's `env` (check that `/mnt/wslg` exists; run `wsl --update` on Windows if not). Without them Chromium runs headless; ask the agent for `browser_take_screenshot` before Submit to see the form.
- **Tabs or buttons not clickable on WSLg:** Chromium's native Wayland window often ignores clicks on its tab strip and toolbar under WSLg. `--config .agents/playwright-mcp.json` (already in the project MCP configs) starts it with `--ozone-platform=x11`, which fixes this. Add it to your own MCP config too, then restart the MCP server (close the old browser window first).

## Check Gmail for employer replies

Tailrd can scan your Gmail **Primary**, **Spam** and **Trash** folders (read-only IMAP with a Google App Password — zero extra dependencies) for application receipts, interview invitations, offers and rejections in German and English, match them to your tracked applications, and let you review and approve status updates.

- **Setup:** Open **Settings** in the Web UI (or edit `.env`) and set `TAILRD_GMAIL_ADDRESS` and `TAILRD_GMAIL_APP_PASSWORD` (create an App Password under Google Account → Security → 2-Step Verification → App passwords). Optional: `TAILRD_MAIL_SCAN_DAYS` (default `30`) and `TAILRD_MAIL_FOLDERS` (default `primary,spam,trash`).
- **Web UI:** Go to **Applications → Check Gmail** (`/tracker/mail`), click **Scan Gmail now**, review proposed updates (with a warning if an interview or offer landed in Spam or Trash), then apply or dismiss.
- **CLI:**
  ```bash
  tailrd tracker scan-mail                              # scan Primary, Spam, Trash and preview proposals
  tailrd tracker scan-mail --days 45 --folders primary,spam --apply
  ```
- **Privacy:** Strictly read-only (`EXAMINE` + `BODY.PEEK`) — emails are never marked as read, moved or deleted, and email text is classified locally with DE/EN rules and never sent to an AI model.

## Develop

```powershell
.\scripts\check.ps1          # ruff, format check, mypy strict, pytest (incl. golden PDFs and Chromium)
./scripts/check.sh           # the same on macOS and Linux
.\.venv\Scripts\python.exe -m pytest tests/golden --update-golden   # after an intended layout change
```

Docs: `docs/PRD.md`, `Architecture.md`, `Rules.md`, `Design.md`, `Tasks.md`, `Memory.md` (current status and decisions).