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
.\.venv\Scripts\tailrd.exe serve      # http://127.0.0.1:8000
```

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

- Sent to the model: your work history, education, skills, your answers, the job text. Photo, signature, name, contact details, birth date, nationality and marital status are never sent (the app blocks requests that contain them).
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

Install the `mcp` extra, set up Tailrd as usual (profile imported, AI model in `.env`), then add Tailrd to your client. Tailrd reads `.env` and `data/` from its own folder, so the command changes into that folder first. Replace `/home/you/tailrd` with your Tailrd folder.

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
.\.venv\Scripts\python.exe -m pytest tests/golden --update-golden   # after an intended layout change
```

Docs: `docs/PRD.md`, `Architecture.md`, `Rules.md`, `Design.md`, `Tasks.md`, `Memory.md` (current status and decisions).