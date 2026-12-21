# Tailrd

Tailrd turns your profile and a job ad into a tailored CV and cover letter (PDF and Word, German or English). It also shows how well you fit the job and keeps track of your applications.

- **It never makes things up.** If your profile doesn't cover something, it asks you.
- **It runs on your computer.** Your name, contact details, photo and signature are never sent to an AI model.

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

The agent asks whether to wait for your OK before it submits. You handle logins and CAPTCHAs yourself.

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
- **Employer replies:** Tailrd can check your Gmail for replies, read-only. [Set it up](docs/Guide.md#check-gmail-for-employer-replies).

## More help

The [full guide](docs/Guide.md) covers all [commands](docs/Guide.md#command-line), [layouts](docs/Guide.md#layouts), [privacy](docs/Guide.md#privacy), [scanned CVs and Ollama](docs/Guide.md#working-offline-with-ollama), [Claude Desktop](docs/Guide.md#use-tailrd-from-an-mcp-client), [agent settings](docs/Guide.md#automate-with-ai-coding-agents) and [development](docs/Guide.md#develop).
