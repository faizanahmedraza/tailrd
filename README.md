# Tailrd

[![Sponsor](https://img.shields.io/badge/Sponsor-GitHub%20Sponsors-ea4aaa?logo=githubsponsors&logoColor=white)](https://github.com/sponsors/faizanahmedraza)
[![License: AGPL v3](https://img.shields.io/badge/License-AGPL_v3-blue.svg)](LICENSE)

**Your application, fitted to every job.**

Tailrd is a local-first, privacy-first job application studio (Web UI, CLI, and MCP server for AI agents). It turns one or more master profiles and a job ad into tailored, fact-checked, human-sounding **DE/EN CVs and cover letters** (PDF & Word), **open-ended portal answers**, **email drafts**, **quick go/no-go and ATS/fit reports**, and an **application tracker** with read-only **Gmail reply scanning**.

- **Zero fabrication.** Every claim traces back to your profile or confirmed answers; gaps are asked as short questions, unconfirmed reasons and copied posting text are flagged, and nothing is invented.
- **Private and local-first.** Runs on your computer with readable files on disk. Your name, contact details, references, birth data, photo, and signature are never sent to an AI model (and hidden-text traps in fetched job pages are stripped before the AI sees them).
- **Honest job screening & tracking.** Fast go/no-go checks (prior applications, passed deadlines, agencies, years of experience, PhD roles, German level, pay, and permit/citizenship rules) before spending AI credits, plus deterministic ATS/fit scoring, interview/rejection stats by board and CV version, CV diffing, and multi-profile isolation.
- **Works with or without an API key.** Use Gemini, OpenAI, Anthropic, local Ollama, or let an AI coding agent write directly on your own Claude / Antigravity plan over MCP.

[![Watch the Tailrd demo video](docs/assets/demo-preview.png)](https://www.faizanahmedraza.com/demos/tailrd_demo.mp4)

## Install

You need [Python 3.11 or newer](https://www.python.org/downloads/). Run these commands in the Tailrd folder.

**Windows (PowerShell)**

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[mcp]"
playwright install chromium
Copy-Item .env.example .env
```

**macOS and Linux**

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[mcp]"
playwright install chromium
cp .env.example .env
```

Then choose who writes your documents:

| Option | What to do |
|---|---|
| **API key** (Gemini, OpenAI or Anthropic) | Set the provider and key in `.env` or on the Settings page |
| **Ollama** (free, stays on your computer) | Install [Ollama](https://ollama.com), then run `ollama pull qwen3:14b` |
| **Your Claude or Antigravity plan** (no API key) | See [Use it with an AI agent](#use-it-with-an-ai-agent) |

Run `tailrd doctor` to check that everything works.

## Use it

```bash
tailrd serve
```

Open http://127.0.0.1:8000, then:

1. **Add your profile.** Upload your CV and check what was read.
2. **Paste a job ad** or a link to it.
3. **Answer the questions** about anything your profile doesn't cover.
4. **Choose** the language and layout.
5. **Download** your CV, cover letter and fit report, and track the application.

New here? Press **Take the tour** at the bottom of any page.

In a new terminal, activate the environment again (the second install command) before you use `tailrd`.

## Use it with an AI agent

An agent such as Claude Code, Codex, Cursor or Antigravity can find jobs, write your documents and fill in the application forms.

1. Install [Node.js](https://nodejs.org), which the agent's browser needs.
2. Open the Tailrd folder in your agent and allow the `tailrd` and `playwright` servers. Some agents need [one more step](docs/Guide.md#automate-with-ai-coding-agents).
3. Ask in plain words:
   - "Find 5 data analyst jobs in Berlin that fit my profile."
   - "Apply to this job: <link>. Let me review before you submit."
   - "Which applications need a follow-up?"

The agent asks whether to wait for your OK before it submits, answers open-ended form questions with Tailrd's verified application answers (always waiting for your review of new open answers), and hands over logins and CAPTCHAs to you. You can also run several agents side by side, each pinned to its own profile and browser logins with `TAILRD_PROFILE=<id>`.

**Who writes the text?** You choose, and you can switch at any time:

| Say this | Who writes | Where to change the model |
|---|---|---|
| "Use my plan to write" | Your agent, on your own plan | In the agent. For Claude Code writing: `model:` in `.claude/agents/tailrd-writer.md` |
| "Use Tailrd's model" | Your API key or Ollama | `.env` or the Settings page |

Tailrd's own setup has two models. `TAILRD_LLM_WRITE_MODEL` **writes** your CV and letter. `TAILRD_LLM_EXTRACT_MODEL` only **reads** job ads and CVs, so it can be a cheaper one.

## Good to know

- **Your files:** finished documents are in `output/`, your profile and tracker are in `data/`. Git ignores both.
- **API keys:** keep them in `.env` only. Never share or commit that file.
- **Backup:** go to **Settings → Backup and restore**. The ZIP file is not encrypted, so store it safely.
- **Employer replies & multiple profiles:** Tailrd can check your Gmail for replies (read-only), with its own Gmail account, tracker, and upload folder per profile after a complete switch. [Set it up](docs/Guide.md#check-gmail-for-employer-replies).

## More help

The [full guide](docs/Guide.md) covers all [commands](docs/Guide.md#command-line), [layouts](docs/Guide.md#layouts), [privacy](docs/Guide.md#privacy), [scanned CVs and Ollama](docs/Guide.md#working-offline-with-ollama), [Claude Desktop](docs/Guide.md#use-tailrd-from-an-mcp-client), [agent settings](docs/Guide.md#automate-with-ai-coding-agents) and [development](docs/Guide.md#develop).

## Support

If Tailrd helps you land interviews or saves you hours on applications, consider supporting its development on [GitHub Sponsors](https://github.com/sponsors/faizanahmedraza).

## License

Copyright (c) 2026–2027 Faizan Ahmed Raza.

Tailrd is open source under the **GNU Affero General Public License v3.0 only (`AGPL-3.0-only`)** — see [LICENSE](LICENSE) for full terms.

- **Personal & local use:** free to download, run, and modify locally for your own job applications.
- **Hosted / network use & derivatives:** anyone hosting Tailrd (or a modified version) over a network as a web service/SaaS, or distributing modified copies, must release the complete source code under AGPL-3.0 and retain copyright notices.
- **Commercial licensing:** need to host or integrate Tailrd in a proprietary/closed-source product without AGPL-3.0 obligations? Contact the author via [GitHub](https://github.com/faizanahmedraza).
