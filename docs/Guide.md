# Tailrd: Full guide

The details behind the short [README](../README.md). Start there if you are new.

## Setup notes

- `pyproject.toml` is the source of truth for dependencies. `requirements.txt` (runtime) and `requirements-dev.txt` (tests and tools) mirror it for tools that expect those files; install the app itself with `pip install -e .`.
- Put the API key in `.env` only. Never paste it into chat or commit it. Gemini keys come from Google AI Studio (a Google AI Pro subscription does not include API access).
- Behind a corporate proxy, set `HTTPS_PROXY` before `playwright install`, and `TAILRD_HTTP_PROXY` in `.env` for model calls.
- `tailrd doctor` checks Python, fonts, the PDF renderer and the model settings.

## Web interface

1. **Profile**: upload your CV (PDF, DOCX, or text) or paste it, check what was read, and open any row to edit or add items (including local-only references and pronouns). Use the built-in profile check to spot missing numbers, unproven skills, or outdated and conflicting facts. Upload an optional photo and signature under **Profile → Photo & signature**. Keep as many profiles as you need (for example, one per job track) and switch between them from the top bar or **Manage profiles**.
2. **New application**: paste a job ad or a link right on **Home** (or **Apply → New application**). Hidden-text traps in fetched job pages are stripped automatically before anything reaches an AI. A fast go/no-go check warns you before spending AI credits about earlier applications, passed deadlines, agencies, German level, years of experience (separating student/intern roles from full-time work), PhD positions, pay, and work-permit or citizenship rules. Tailrd lists what the role asks for and asks short questions only for gaps. Every job is saved under **In progress** right away so you can pause and continue later, even after a restart.
3. **Options**: pick the language (auto, German, English, or both), CV and cover letter layout, optional photo/signature and personal details, or **Keep the CV on one page**, and preview the exact text before anything goes to an AI model. Editable Word files are created by default alongside PDFs, and all headings, job titles, levels, and places follow the document's language.
4. **Report, answers & tracker**: review your PDFs, fit score, stricter level-aware recommendation, next steps, and interview prep, rewrite just the cover letter if needed, and draft, edit, or regenerate open-ended portal answers with an adjustable character limit (**Apply → Application answers**, saved in each job's folder, with copied-passage and unconfirmed-sentence checks). Every application is tracked under **Apply → Applications** with live search, quick refresh, date & time follow-up reminders, status history, interview/rejection stats by job board and CV version, follow-up/thank-you/cold email drafts, CV comparison, Gmail reply checks, and CSV import/export.

**Backup:** **Settings → Backup and restore** (or `tailrd backup E:\` and `tailrd restore <file>`) saves your profiles, tracker, answers, documents, and settings in one ZIP file so you can move or restore them safely. It leaves out API keys, your Gmail app password, and your extra documents folder (the ZIP is not encrypted).

**Switching profiles:** pick a profile in the top bar and a small window asks what to switch; Cancel or Esc keeps the profile in use. A **complete switch** gives the profile its own applications, unfinished jobs, search preferences and job folders (in `output/_Profiles/`); those of your other profiles are hidden, not deleted. **Profile only** keeps one shared list for all profiles. Saved answers, photo, signature and documents always follow the profile. Best-fit roles do too: a copied profile starts without the suggestions of the old one. After a complete switch, **Check Gmail** only looks for replies to the selected profile's applications, in that profile's own Gmail account: add it under **Settings → Gmail replies** while the profile is selected. The first profile keeps the account you already set up; a profile without its own account has none. If two profiles use the same Gmail account, a reply about the other profile's application is only listed with the profile to switch to, and when both had already applied for the same job Tailrd asks you to check first.

**Comparing two CVs:** open **Compare two CVs** at the bottom of **Apply → Applications**. On each side, type at least 2 letters of the company or role, or a number such as `#12`, and pick an application from the list. Only applications with documents are listed, 20 at most. **Compare** then shows line by line what differs.

**Same job in two profiles:** after a complete switch, profiles with the same Gmail account or the same contact email count as one applicant. Only one of them can apply for a job. If you withdraw that application (status **Withdrawn**), another profile may apply; from then on the job is locked in the first profile. Profiles with different addresses are not limited. The AI provider, fonts, default layouts and the extra documents folder are shared by all profiles.

## Command line

```powershell
tailrd profile import my_cv.pdf               # read and confirm your active profile
tailrd profile list                           # your profiles (* = active)
tailrd profile use data-roles                 # switch profile; asks: complete switch or profile only
tailrd profile use data-roles --complete      # own applications, unfinished jobs and search preferences
tailrd profile use data-roles --profile-only  # applications shared by all profiles
tailrd profile new "Data roles" --copy        # add a profile, optionally a copy of the active one
tailrd profile summary                        # facts and saved answers (ans-1, ans-2, ...) of the active profile
tailrd profile forget-answers ans-3 ans-7     # delete saved answers of the active profile
tailrd job check samples\jd_de.txt            # go or no-go before you spend AI credits
tailrd job analyse samples\jd_de.txt          # read a job and answer questions
tailrd apply samples\jd_de.txt --lang both    # CV, letter and report in one go
tailrd apply --url https://example.com/job --lang en --layout ats_safe --no-photo
tailrd tracker list                           # your applications
tailrd tracker set 3 applied --note "sent by email" --follow-up 2026-11-20
tailrd tracker set 3 applied --found-on LinkedIn --salary "52,000 EUR" --link https://example.com/job
tailrd tracker show 3                         # everything about one application, with its status history
tailrd tracker replies                        # interviews and rejections per job board and CV version
tailrd job letter 3                           # write only the cover letter again
tailrd profile check                          # missing numbers, unproven skills, outdated or conflicting facts
tailrd tracker due                            # follow-ups that are due
tailrd tracker email 3 --kind follow-up       # draft an email (or thank-you, cold); you send it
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

- Sent to the model: your work history, education, skills, your answers, the visible job text (hidden text traps in HTML job pages are stripped first). Photo, signature, name, contact details, references, pronouns, birth date, birth place, nationality and marital status are never sent: they are not part of what is put together for the model. As a second check, the app stops any request that contains your name, email, phone number, reference contacts, street, birth date or the photo and signature file names.
- Birth date, nationality, marital status and birth place stay off the CV unless you tick them for an application.
- With a remote provider the sent text goes over the internet. Choose Ollama to stay fully local. The options page shows the exact payload before anything is sent.

## Working offline with Ollama

Install [Ollama](https://ollama.com), run `ollama pull qwen3:14b`, then set `TAILRD_LLM_PROVIDER=ollama` in `.env` (or on the Settings page, which lists the installed models). `tailrd doctor` checks that Ollama is running and the models exist. Everything then runs on this computer, including PDF rendering. A remote Ollama server (`TAILRD_LLM_BASE_URL` not pointing at localhost) is shown as remote.

Scanned CVs: install [Tesseract](https://github.com/tesseract-ocr/tesseract) with German and English data and tick "My PDF is a scan" (or use `--ocr`). On Windows: `winget install UB-Mannheim.TesseractOCR`; this adds English only, so also put [`deu.traineddata`](https://github.com/tesseract-ocr/tessdata_fast) into `C:\Program Files\Tesseract-OCR\tessdata`. The page images stay on this computer.

## Optional AI integrations

Four optional parts, each a separate install. Without them Tailrd works as before; `tailrd doctor` shows which are installed and what each one uses. In every one of them, model calls still go through Tailrd's privacy guard (your name, contact details, birth data, photo and signature are never sent), generated text is still fact-checked, and the scores stay the same.

| Extra | Install | What you get |
|---|---|---|
| `mcp` | `pip install -e ".[mcp]"` | Use Tailrd from Claude Desktop, Claude Code or another MCP client (below) |
| `rag` | `pip install -e ".[rag]"` | Search over your own facts: a small local model gets the facts that matter for the job; earlier answers and similar applications are offered |
| `graph` | `pip install -e ".[graph]"` | The run as a LangGraph graph; the job flow can be resumed from another process (`tailrd graph` shows it) |
| `crew` | `pip install -e ".[crew]"` (Python 3.11 to 3.13) | The review panel runs as a CrewAI crew |

Several at once: `pip install -e ".[mcp,rag,graph]"`. `crew` can be added to that list on Python 3.11 to 3.13, which CrewAI supports. The review panel does not need it: without CrewAI it uses a built-in engine with the same reviewers.

**Search over your facts (`rag`).** Keyword search always works. With [Ollama](https://ollama.com) running, also run `ollama pull bge-m3` for meaning-based search (German and English). `tailrd rag status` shows the mode, `tailrd rag rebuild` rebuilds the index. When the model's context is small, the CV and letter get the most relevant facts; the report says how many detail lines were not sent, and "Show exactly what is sent" shows the same subset. Set `TAILRD_RAG_BUDGET_CHARS` to choose the size yourself.

**Second opinions (review panel).** Tick "Also ask three AI reviewers" on the options page, or use `tailrd apply --review`. A recruiter, a hiring manager and an ATS reviewer comment on the finished documents (about 3 extra AI calls per language). Their notes appear under "Second opinions (AI, not scored)". Proposed wording is shown only if it passes the fact check. On the report page, **Use this wording** puts it into your CV or letter without another AI call: Tailrd checks facts, language and style again, writes the files new and works out the report again. Wording that fails a check is refused, and your files stay as they are. The reviewers themselves never change a score or a document. `TAILRD_REVIEW_PANEL=true` makes it the default.

### Use Tailrd from an MCP client

Install the `mcp` extra (`pip install -e ".[mcp]"`), set up Tailrd as usual (profile imported, AI model in `.env`), then open the repo in a supported client or register it globally. Project-level MCP configs are already included in `.mcp.json` (Claude Code and portable clients), `.cursor/mcp.json` (Cursor) and `.vscode/mcp.json` (VS Code / GitHub Copilot) using `scripts/hooks/run_mcp.sh` (switch to `scripts/hooks/run_mcp.cmd` on native Windows without Git Bash/WSL). For global setups, Tailrd reads `.env` and `data/` from its own folder, so the command changes into that folder first — replace `/home/you/tailrd` with your Tailrd folder.

**No API key? Let the agent write.** Tell your agent "use my plan to write" (it calls `use_writer("agent")`), or set `TAILRD_MCP_WRITER=agent` in `.env`. Claude Code or Antigravity then writes the CV, letter, form answers and emails on your subscription, and Tailrd still checks every claim and makes the PDFs. You choose the models in the agent; for Claude Code the writing model is `model:` in `.claude/agents/tailrd-writer.md`. Tailrd never touches your subscription login. The web UI and the command line still need an API key or Ollama for AI text.

By default the client's AI model only orchestrates: Tailrd's own configured model writes the documents. Tool results pass the same privacy filter as AI requests, so the client never sees your name, contact details, birth data, photo or signature. Saving an answer to your profile asks you to confirm first; clients that cannot ask keep the answer for that job only. There are no delete tools.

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

Then ask, for example: "Use Tailrd to tailor my CV for this job: <link or text>". The `tailor_for_job` prompt walks through the steps: quick go or no-go, analyse the job, answer the questions, preview what is sent, generate. Other tools: fit report, tracker (list, due follow-ups, set status), layouts, and job search when it is enabled in Settings.

## Automate with AI coding agents

This repository ships ready-to-use agent instructions, skills, MCP configs and safety guardrails so you can run Tailrd from **Claude Code**, **OpenAI Codex**, **Antigravity (`agy`) & Gemini CLI**, **Cursor**, **GitHub Copilot / Copilot CLI**, **Grok Build**, or **Muse Code**.

### Quick start: apply for jobs with an AI agent

1. **Install Tailrd** as in [Install](../README.md#install), plus the agent connection:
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
   In the same message it asks about skills the jobs want and your profile doesn't show, for all
   jobs together and each skill once. Reply for example `1a, 2b at Acme for server setup, 6 months,
   3c`: a) its suggestion from your profile, b) yes, and where, c) not used (never asked again),
   d) skip for now. No CV or letter is written before you have answered.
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

1. **Unfinished jobs first, then credit-free search:** Before starting new jobs, the agent finishes any applications still in `draft` or started without documents. It picks your active Tailrd profile (or imports your CV if you have none yet), reuses its saved facts (`profile_summary` + `tailrd search prefs`), and searches with **its own web search** by default (only spending `.env` credits if you allow it). It skips companies already in your tracker, checks your standing limits (salary floor, German level, max years, PhD roles), runs a fast go/no-go check before using AI, and asks once about roles in a second language or the optional **3-reviewer AI panel** (`--review`).
2. **Truthful, human-sounding documents:** The agent passes each job into Tailrd (`tailrd mcp` or `.venv/bin/tailrd`), asks you about real gaps (never inventing facts), asks before saving new answers to your profile, and builds ATS-ready DE/EN PDF + DOCX files plus a fit report and interview prep. If a cover letter is flagged as needing edits, it rewrites the letter before sending.
3. **Portal filling, uploads, and submission (`review` or `autopilot`):** Tailrd itself never submits forms. A browser-capable agent fills the form from `tailrd profile portal-fields --json`, stages and uploads your CV, cover letter, and matching **additional documents** (`tailrd profile docs --add <file>` or `TAILRD_EXTRA_DOCS_DIR` in Settings) via `tailrd tracker stage-files <id>`, then cleans up the temporary copies. It asks once whether you want **review** (wait before Submit) or **autopilot**; open questions on the form ("Why us?") are filled with Tailrd's application answers, and the agent asks you for what is missing and waits for your review of them in both modes. Both also pause for logins/2FA, CAPTCHAs, or questions your profile cannot answer, leaving that tab open so you can finish it and reply "done".
4. **Everything tracked:** Submitted applications are marked `applied` with a follow-up reminder (7 days by default), saving the job link, source, salary, files sent, and exact form answers. Follow-up, thank-you, and cold emails are only drafted for you to send.

Set fixed choices (search engine, search criteria, review panel, submission mode, uploads, one-page resume or full CV, photo/signature, follow-up days, and job limits) in the git-ignored `.agents/policy.local.json`, for example `{"automation": {"submission_mode": "review", "review_panel": "off"}}`. Agents read the merged settings with `./scripts/hooks/run_python.sh scripts/hooks/policy.py automation`; safety stops cannot be turned off.

### Guardrails, skills and agent files included

| Area | Files | What it does |
|---|---|---|
| **Instructions** | `AGENTS.md`, `CLAUDE.md`, `GEMINI.md`, `.github/copilot-instructions.md`, `.cursor/rules/tailrd.mdc` | Shared repo architecture, exact build/test commands, coding conventions, privacy boundary and off-limits paths |
| **Job-tailoring skill** | `.agents/skills/tailor-application/SKILL.md`, `.claude/skills/tailor-application/SKILL.md` | On-demand playbook: profile check, credit-free job search, tracker de-duplication, language scope, gap Q&A, layouts, portal filling, review/autopilot submit and tracking |
| **Plug-and-play MCP** | `.mcp.json` (Claude Code), `.codex/config.toml` (Codex), `.cursor/mcp.json`, `.vscode/mcp.json`, `scripts/hooks/run_mcp.sh` / `.cmd` | Auto-starts `tailrd mcp` from the repo root plus the local Playwright browser (`playwright`, needs Node.js) for portal filling, with zero hardcoded user paths |
| **Policy & lifecycle hooks** | `.agents/policy.json`, `.agents/hooks.json` (Antigravity), `.claude/settings.json` (Claude Code), `.codex/hooks.json` (Codex), `.cursor/hooks.json` (Cursor and Grok Build's Agents Window), `scripts/hooks/guard_command.py`, `scripts/hooks/post_edit_check.py` | Allows safe read/test commands, blocks destructive commands and direct reads/writes to `.env`, `data/` and `output/`, requires confirmation to edit guardrails (Claude Code edits always follow your own permission mode), auto-formats Python with Ruff, enforces `TID251` (`GuardedLlmClient`), validates JSON/YAML, and scans for leaked API keys |
| **Privacy index ignores** | `.cursorignore`, `.geminiignore` | Keeps `.env`, `data/` and `output/` out of IDE/agent semantic indexes |

To customize allowed commands or post-edit checks locally without modifying tracked files, add overrides in git-ignored `.agents/policy.local.json` (or `.claude/settings.local.json` for Claude Code).

### Several agents at once, one profile each

By default an agent works with the active profile, so when one session switches, all of them do. To let agents work side by side, fix each session to one profile: open one terminal per profile in the Tailrd folder and set `TAILRD_PROFILE` (ids: `tailrd profile list`) before you start the agent.

```powershell
$env:TAILRD_PROFILE = "data-roles"; claude     # Windows PowerShell
```
```bash
TAILRD_PROFILE=data-roles claude               # Linux, macOS, WSL
```

- **What it does:** the session always works as after a complete switch to that profile, with its own applications, unfinished jobs, answers, search preferences, job folders and upload folder. It cannot switch or change profiles, or open another profile's jobs. A wrong id gives an error, never another profile.
- **What it leaves alone:** the web page and sessions without `TAILRD_PROFILE` keep using the active profile and can switch at any time. Do not put `TAILRD_PROFILE` in `.env`; it is ignored there.
- **Own browser logins:** the Playwright browser of such a session keeps its logins in `~/.cache/tailrd-browser/<id>/`, so log in to each job portal once per profile. The agent does not use your own Chrome there, because its logins are shared. Deleting a profile does not delete this folder; remove it yourself.
- **One session per profile:** two sessions fixed to the same profile cannot open its browser at the same time.
- **Your own MCP registration wins:** if you registered `playwright` yourself (`claude mcp list` shows the command), it replaces the one from this project. Let it start `node /path/to/tailrd/scripts/hooks/run_browser.mjs`, otherwise all sessions share one browser.

### Browser automation with Playwright MCP

**Claude in Chrome first:** if Claude Code runs on native Windows, macOS or Linux with the [Claude in Chrome](https://code.claude.com/docs/en/chrome) extension (`claude --chrome`, or `/chrome` → "Enabled by default"), the agent uses your own Chrome and its saved logins instead of Playwright. Chrome integration is not supported when Claude Code runs in WSL, so on WSL the agent uses Playwright, whose window appears on your Windows desktop.

Tailrd intentionally never submits forms on its own. The project MCP configs for Claude Code, Codex, Cursor and VS Code already start Microsoft's official local `@playwright/mcp` as `playwright` (needs Node.js; uploads stay limited to the project folder, where `tailrd tracker stage-files` puts the files). For Antigravity, register it yourself:

```json
{
  "mcpServers": {
    "tailrd": {
      "command": "/path/to/tailrd/scripts/hooks/run_mcp.sh",
      "args": []
    },
    "playwright": {
      "command": "node",
      "args": ["/path/to/tailrd/scripts/hooks/run_browser.mjs"]
    }
  }
}
```

- **Why this setup:** 100% local (matches Tailrd's privacy-first architecture), uses Playwright's bundled Chromium (`--browser chromium`, no system Chrome or `DevToolsActivePort` required), and keeps job-portal logins separate from your personal browser.
- **For Antigravity IDE / `agy`:** Place this in `~/.gemini/config/mcp_config.json` (or **Additional Options `...` → MCP Servers**). If you install Node via `nvm`, use the full path to `node` (e.g. `~/.nvm/versions/node/<ver>/bin/node`) and include its `bin` folder in `env.PATH`.
- **Watch the browser live on WSL2:** WSLg shows Linux windows on the Windows desktop only when the MCP process gets the display variables. Add `"DISPLAY": ":0"` and `"WAYLAND_DISPLAY": "wayland-0"` to the `playwright` server's `env` (check that `/mnt/wslg` exists; run `wsl --update` on Windows if not). Without them Chromium runs headless; ask the agent for `browser_take_screenshot` before Submit to see the form.
- **Tabs or buttons not clickable on WSLg:** Chromium's native Wayland window often ignores clicks on its tab strip and toolbar under WSLg. `--config .agents/playwright-mcp.json` (already in `run_browser.mjs`) starts it with `--ozone-platform=x11`, which fixes this. Add it to your own MCP config too, then restart the MCP server (close the old browser window first).

## Check Gmail for employer replies

Tailrd can scan your Gmail **Primary**, **Updates**, **Spam**, and **Trash** folders (read-only IMAP with a Google App Password — no extra packages needed) for receipts, interview invites, offers, and rejections in German and English, match them to your applications, and let you review updates before applying them.

- **Setup:** Open **Settings** in the Web UI (or edit `.env`) and set `TAILRD_GMAIL_ADDRESS` and `TAILRD_GMAIL_APP_PASSWORD` (create an App Password under Google Account → Security → 2-Step Verification → App passwords). Optional: `TAILRD_MAIL_SCAN_DAYS` (default `10`) and `TAILRD_MAIL_FOLDERS` (default `primary,updates,spam,trash`, also supports `all_mail`).
- **Web UI:** Go to **Applications → Check Gmail** (`/tracker/mail`), click **Scan Gmail now**, review proposed updates (with a warning if an interview or offer landed in Spam or Trash), then apply or dismiss.
- **When it only asks:** a status changes by itself only when the email fits the company **and** the job (most words of the title, or the reference number). If only the company fits, for example a courier job at a company where you applied for a software job, the update is marked **Check first**, is not ticked, and nothing changes until you confirm it. `--apply` skips these too.
- **CLI:**
  ```bash
  tailrd tracker scan-mail                              # scan default folders and preview proposals
  tailrd tracker scan-mail --days 45 --folders primary,updates,spam --apply
  ```
- **Privacy:** Strictly read-only (`EXAMINE` + `BODY.PEEK`) — emails are never marked as read, moved, or deleted, and email text is checked locally with DE/EN rules and never sent to an AI model.

## Develop

```powershell
.\scripts\check.ps1          # ruff, format check, mypy strict, pytest in parallel (incl. golden PDFs and Chromium)
./scripts/check.sh           # the same on macOS and Linux
.\.venv\Scripts\python.exe -m pytest tests/golden --update-golden   # after an intended layout change
```

Install the development tools first: `pip install -e ".[dev]"`.

Docs: `docs/PRD.md`, `Architecture.md`, `Rules.md`, `Design.md`, `Tasks.md`, `Memory.md` (current status and decisions).