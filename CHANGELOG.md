# Changelog

## 1.3.0 (2027-01-02)

- **Cover letters of 240 to 350 words:** German letters often came out at about 210 words. The AI now gets a length per paragraph, and a letter that is still short gets up to two more requests for the missing words. The longer text is used only when it passes the fact and style checks at least as well (`letter_writer.py`, prompt `letter_write` v7).
- **Use a reviewer's wording with one click:** the "Second opinions" on the report page show the passage as it is now next to the proposed wording, with a **Use this wording** button. Tailrd checks facts, language and style again, changes only that document and updates the report, without an AI call. Wording that would fail a check gets no button (for example when it takes the company name out of the letter), and your files stay as they are (`review/apply.py`, `pipeline.py`, prompt `review_task` v2).
- **CrewAI next to the MCP server:** `pip install -e ".[mcp,rag,graph,crew]"` now works in one environment; CrewAI no longer needs its own (`pyproject.toml`, `doctor.py`). Fixed on the way: with LangGraph and CrewAI both installed, asking for the second opinions stopped the whole run with an error (`review/crew.py`).
- **Reviewers see your CV as it is printed:** they got English headings and a grade without its label for a German CV, and complained about mistakes that were not there (`review/panel.py`).
- **One question round for a batch of jobs:** when you ask an agent to apply to several jobs, it reads all of them first and asks about missing skills once, for all jobs together, before any CV or letter is written. It suggests an answer only when your profile shows the skill. "I haven't used it" is remembered; "Skip for now" stays open for the next job (`SKILL.md`, `AGENTS.md`, `docs/Guide.md`, MCP instructions in `mcp_server/server.py`).

## 1.2.2 (2027-01-02)

- **License updated to GNU AGPL-3.0:** replaced the custom non-commercial license with the official OSI-approved **GNU Affero General Public License v3.0 (AGPL-3.0)** in `LICENSE`, with dual commercial-licensing inquiries noted in `README.md`.

## 1.2.1 (2027-01-02)

- **License updated (non-commercial, local-use only):** replaced the MIT license with the Tailrd Non-Commercial Local-Use License in `LICENSE` (personal local use only; no commercial use, hosted/multi-user deployment, or redistribution without written permission) and documented it in `README.md`.
- **GitHub Sponsors:** added `.github/FUNDING.yml` (`faizanahmedraza`) and Sponsor badge/section in `README.md`.

## 1.2.0 (2027-01-01)

- **Stricter recommendation:** a job one level above your experience is "Yes" at best, two levels above "Maybe", and "Strong Yes" also needs the years the posting asks for. Student jobs, internships and thesis work count up to junior level only and are named apart; the total years stay as they were. The quick check points out years you reach only with student work (`scoring/recommendation.py`, `scoring/ats.py`, `gaps/detector.py`, `jd/check.py`).
- **Quick job check, two more stops:** a passed application deadline in the text ("Bewerbungsfrist: 01.11.2026") counts as closed, also in the job search, and a new line points out citizenship rules, security clearance and "no visa sponsorship" before AI credits are spent (`jd/check.py`, `search/verify.py`).
- **Hidden text in job pages:** text a visitor cannot see (hidden blocks, zero font size, invisible characters) no longer reaches the AI. Employers use it as a trap for AI tools. Tailrd warns you when a larger hidden part was left out, for example a collapsed section (`jd/html_text.py`, `jd/extractor.py`).
- **Copied passages:** a passage taken word for word from the posting in a CV, letter or form answer is written again, and named in a warning if it stays. Company, job title, skills and your own CV wording do not count (`generate/humanizer.py`).
- **Open questions on application forms:** agents now answer every open question ("Why us?", "What have you built?"), optional ones too, with Tailrd's application answers and fill them in. They ask you for what is missing and wait for your review before Submit, in autopilot too (`SKILL.md`, `AGENTS.md`, MCP instructions in `mcp_server/server.py`).
- **Updated project description & docs:** refreshed the project metadata (`pyproject.toml`, `tailrd/__init__.py`, `cli.py`), `README.md`, `docs/Guide.md`, `docs/Architecture.md`, and `docs/Memory.md` to reflect all v1.x capabilities.

## 1.1.1 (2026-12-30)

- **Link as job reference:** a posting whose reference is a web link no longer gives a letter with "Ref. https"; the link is ignored (`jd/slug.py`, `jd/html_text.py`, `jd/extractor.py`).

## 1.1.0 (2026-12-29)

- **Change character limit when regenerating an answer:** each saved form answer on the Application answers page and on the job report now has a **Max chars** input next to **Regenerate** (pre-filled with its current limit; leave blank for open-ended) so you can fix a wrong limit without deleting and re-entering the question (`essays/service.py`, `routes_answers.py`, `routes_generate.py`, `answers.html`, `jobs_report.html`).
- **Interviews instead of "replies":** `tailrd tracker replies` and the tracker page show interviews, rejections and unanswered applications apart. Before, a rejection counted as a reply and made the numbers look good. The same place typed in several ways ("Ashby", "Company careers page (Ashby)") is one row; the tracker keeps what you typed (`tracker/replies.py`).
- **Stricter quick job check:** it also says when a posting asks for more years than you have, looks like a PhD position, or names a yearly salary in euros, and points out pay below your expectation (`jd/check.py`).
- **Invented reasons in form answers:** the AI may no longer fill gaps in your story (how, why, in which order) and has to name any such sentence it still wrote, which Tailrd shows as "Confirm it or take it out" (`answer_writer.py`, prompts `answer_write` v6 and `answer_write_batch` v4).
- **Answers that disagree with your CV:** the profile check finds different years for one skill, another language level, and a senior job title no job in your CV has (`profile/check.py`).

## 1.0.0 (2026-12-23)

- **Smooth profile switch:** choosing a profile in the header opens a small window at once with "Switch everything" and "Switch only the profile". Before, it showed "Processing..." and then jumped to another page. Cancel or Esc keeps the profile in use.
- **Search in "Compare two CVs":** each side is a search box instead of a dropdown with every application. Typing 2 characters (company or role) or a `#number` lists the matching applications that have documents, 20 at most.
- **Application list for agents in pages:** MCP `tracker_list` returns 50 applications per page with the total number. With hundreds of applications the full list was too long for an agent to read.
- **Scanned CVs on Windows:** Tailrd finds Tesseract in its normal install folder, although the installer does not add it to PATH (`profile/ocr.py`).
- **`tailrd doctor` with a wrong `TAILRD_PROFILE`:** it names the profiles you can use instead of stopping with a program error.
- **Faster pages:** with a stopped Ollama, most pages waited about 0.6 s and Settings about 2 s. The answer is now kept for 15 seconds for display, and Tailrd asks Ollama on `127.0.0.1` instead of `localhost`. Scripts, styles and fonts stay in the browser cache until they change (`api/main.py`).
- **Own Gmail account per profile:** after a complete switch, **Settings → Gmail replies** saves the account for the selected profile only, and a profile without one has none (new setting `TAILRD_GMAIL_ACCOUNTS`). The first profile keeps the account you already set up. Replies found for one profile are no longer shown after switching to another, and deleting a profile removes its account (`mail/accounts.py`, `config.py`).
- **One application per job and mailbox:** profiles that keep their own applications but share a mailbox (same Gmail account or same contact email) can no longer apply for the same job. The quick check says no-go, and creating documents or marking it as applied is refused in the web UI, CLI and MCP. After the first profile withdraws, another may apply; the job is then locked in the first one (`tracker/shared.py`).
- **Gmail check asks when only the company fits:** a status changes by itself only when the email also fits the job title or the reference number. Otherwise the update is marked "Check first", not ticked, and skipped by `--apply` (`mail/match.py`, `mail/service.py`).
- **Two profiles on one Gmail account:** when both had already applied for the same job, an employer reply is marked "Check first", not ticked and never applied by itself. A reply that fits another profile's application better is only listed, with the profile to switch to (`mail/service.py`).
- **Own upload folder per profile:** `tailrd tracker stage-files` uses `.playwright-mcp/upload-<profile>/` after a complete switch, so cleaning up for one profile leaves the files of another alone. The extra documents folder stays shared.
- **Agents side by side:** start an agent with `TAILRD_PROFILE=<id>` and that session works with this one profile only, as after a complete switch: it cannot switch, or open another profile's jobs. The web page and other sessions are not affected (`profile/registry.py`). Its Playwright browser has its own logins in `~/.cache/tailrd-browser/<id>/` (`scripts/hooks/run_browser.mjs`, now used by all project MCP configs).
- **Company named as contact:** a posting with "Kontakt: Acme GmbH" no longer gives a letter that greets the company like a person ("Guten Tag Acme GmbH"); it uses the neutral greeting or the real contact named further down. Unfinished jobs saved before this are corrected too (`models/jd.py`, `jd/rules.py`).
- **Documents fully in their own language:** job titles, skill headings, certificate names, language levels and places on the CV were printed as stored in the profile, so a German CV could say "Warehouse Employee" and "Munich". They now follow the CV's language, in both directions, whatever language the profile is in. A translation that changes the level, a number or a technology is refused and your own wording stays. Letters, form answers and emails got the same rule. Titles need an AI writer; places do not. A "copy of my profile" CV keeps its job titles and headings as stored (`generate/cv_writer.py`, `lang/places.py`, prompts).
- **"& Co" in company names:** the letter check no longer asks for the company name again when it is there, for names such as "DO & CO" (`generate/letter_writer.py`).

## 0.39.2 (2026-12-22)

- **Delete saved answers:** `tailrd profile forget-answers ans-3 ans-7` deletes answers of the active profile by the ids `profile summary` shows (`cli_profile.py`, `profile/answers.py`).
- **Copying a profile** no longer takes over the best-fit role suggestions of the old profile, and a complete switch clears the ones an earlier copy took over (`profile/registry.py`).

## 0.39.1 (2026-12-22)

- **Pages load faster when Ollama is not running:** on Windows the search for a local Ollama took up to 3 seconds on pages that compare a job with your profile, whatever AI provider was set. It now gives up after 0.3 seconds per address (`llm/ollama.py`).
- **Faster checks:** `check.ps1` and `check.sh` run the tests in parallel with `pytest-xdist` (new in the `dev` extra); no test was removed.

## 0.39.0 (2026-12-22)

- **Switching profiles asks what to switch:** a *complete switch* gives the profile its own applications, unfinished jobs, search preferences and job folders (`output/_Profiles/<id>/`); *profile only* keeps them shared by all profiles, as before. Saved answers, photo, signature and documents always follow the profile. The web UI, `tailrd profile use/new` (`--complete` / `--profile-only`) and the MCP tool `use_profile` (`switch`) all ask. Nothing is moved or deleted: applications from before this belong to the first profile, and those of a deleted profile show up there (`profile/registry.py`, `tracker/repo.py`, `jd/drafts.py`).
- **Contact name:** a team label or job title after the name ("David Mente Hiring team", "Markus Cremer CEO") is no longer taken as part of it, so a letter no longer starts with "Dear Markus Cremer CEO" (`jd/rules.py`).
- **Job level:** a title with "Internal" or "International" is no longer rated as an internship, which lowered its fit score (`jd/rules.py`).
- **CV import review form:** included **References** in `review_form.py` so references can be added or edited on the import review screen (`test_review_form.py`).

## 0.38.0 (2026-12-22)

- **Profile References section:** Added a local-only **References** section (`Reference`: full name, working relationship, contact number, and email) across `models/profile.py`, `/profile` Web UI (`profile_view.py`, `profile_forms.py`, `profile.html`), `profile/edit.py` (`ref-1`, `ref-2`, ...), `tailrd profile show`, and `tailrd profile portal-fields` (`profile/documents.py`, `cli_profile.py`). Protected reference names, emails, and phone numbers in `llm/payload.py` so they never enter LLM requests or MCP outputs (`test_profile_cards.py`, `test_payload.py`, `test_portal_documents.py`).
- **Profile Pronouns field:** Added an optional local-only **Pronouns** dropdown (`He/Him`, `She/Her`, `They/Them`, `He/They`, `She/They`, `Other`, `Prefer not to say`) under **Profile → Personal details** and `portal-fields` (`models/profile.py`, `profile/choices.py`, `profile_view.py`, `profile_forms.py`, `profile/documents.py`).
- **Contact name:** the initials badge some job boards show before a name (JOIN: "JT Jonas Tillges") is no longer taken as part of it, so a letter no longer starts with "Dear JT Jonas Tillges" (`jd/rules.py`).
- **Default Anthropic write model:** Updated `DEFAULT_WRITE_MODELS["anthropic"]` to `claude-sonnet-5-6` in `config.py`, `settings.html`, and `test_config.py`.

## 0.37.2 (2026-12-21)

- **Check Gmail** no longer reads a receipt as a rejection when it only says what silence would mean ("if you have not heard from us after 2 weeks, ... we would not be able to move forward"). It also no longer matches an email to an application sent after it, to an employer that runs a recruiting system (mail for other companies via Ashby or Personio), or to a company because of an everyday word ("for the future" and Future Electronics) or its first word in another address (Trust In SODA and trustpilot.com), and a job board email that names another employer no longer matches by job title. An email already recorded for one application is no longer used for another one at the same company, or for one you have set back. `tailrd tracker scan-mail` shows the sender and subject of each proposal.
- **Job reference from a link:** the company's commercial register number (`HRB 14720`, which some career pages give as the job's identifier) is no longer taken for the reference number, so a letter no longer says "Ref. HRB" (`jd/slug.py`).

## 0.37.1 (2026-12-21)

- **Right model names when choosing the writer:** `use_writer` now returns Tailrd's writing and reading models, and without an argument it only shows them. The agent no longer guesses, for example naming the reading model as the writer.
- **Shorter README:** only install, first use and agents; the details moved to `docs/Guide.md`.

## 0.37.0 (2026-12-21)

- **Write without an API key:** an agent connected over MCP (Claude Code, Antigravity...) can write the CV, letter, form answers and emails on the user's own plan. New tools `use_writer`, `writing_task` and `submit_text`, new setting `TAILRD_MCP_WRITER` (default `tailrd`, so nothing changes until it is chosen). Fact check, style check and layout stay the same (`llm/agent.py`). For Claude Code, `.claude/agents/tailrd-writer.md` sets the writing model.

## 0.36.5 (2026-12-18)

- **Job reference from a link:** the company name (`identifier.name` in the page's job data, for example on Ashby) is no longer taken for the reference number, so a letter no longer says "Ref. Neura". Internal UUIDs of the job board are left out too (`jd/html_text.py`).

## 0.36.4 (2026-12-18)

- **Check Gmail** recognises rejections such as "we've decided to move forward with candidates whose experience more closely matches" (English and German) and some 20 other common wordings such as "nicht im weiteren Auswahlprozess zu berücksichtigen" instead of reading them as application receipts. A receipt that only says what happens "if you are not selected" is no longer read as a rejection. It also matches emails to a company the job board gave as one word (tracked as `planetlabs`, email from "Planet").

## 0.36.3 (2026-12-17)

- **Always ask before running `tailrd backup`:**
  - Added interactive confirmation (`Create this backup?`, with `--yes`/`-y` mirroring `tailrd restore`) to `tailrd backup` (`src/tailrd/cli.py`).
  - Added `ask_commands` to `.agents/policy.json`, `scripts/hooks/policy.py`, and `scripts/hooks/guard_command.py` (evaluated before `allow_commands`), plus `Bash(*tailrd backup*)` in `.claude/settings.json` (`permissions.ask`) and rule 7 in `AGENTS.md`, so no AI agent can run `tailrd backup` automatically without explicit user approval across Antigravity, Claude Code, Codex, and Cursor / Grok Build.
  - Added unit and CLI test coverage in `tests/unit/test_agent_hooks.py` and `tests/integration/test_backup.py`.

## 0.36.2 (2026-12-17)

- Added automatic GitHub Releases via `.github/workflows/release.yml`: pushing any `v*` tag (or running manually via `workflow_dispatch`) now extracts that version's notes from `CHANGELOG.md` and publishes a GitHub Release automatically.

## 0.36.1 (2026-12-17)

- **Only fitting skills on the CV:** a short skill heading is no longer filled with unrelated skills. Skills that the job does not ask for and that no job, project or degree shows are left out (named in the report notes), headings that do not fit the job go, long project technology lists are cut to the relevant ones, and `"point cloud"` no longer false-matches `"cloud"` (`generate/cv_writer.py`, `tests/unit/test_cv_writer.py`).
- **Skills listed in fit report & skill review step:** `scoring/report.py` now lists `Skills on this CV` in `analysis.md`, and `.agents/skills/tailor-application/SKILL.md` checks CV skills against the posting before submitting.

## 0.36.0 (2026-12-17)

- **Quick go/no-go job check (`P14-08`):** Added `jd/check.py`, `tailrd job check`, Web UI `/jobs/check` (`_job_check.html`, `jobs_check.html`), and MCP `check_job` to flag earlier applications, closed postings, missing German level, and agency postings before spending AI credits (prompting before AI use on earlier/similar company matches in `cli_job.py`).
- **Full backup & restore (`P14-09`):** Added `backup.py`, `Settings → Backup and restore` (`routes_settings.py`, `settings.html`), and CLI `tailrd backup` / `tailrd restore` — validates the entire ZIP before changing anything, backs up existing data first, and excludes secrets (`.env`, API keys, Gmail app password, and extra docs folder).
- **Tracker history, reply stats & sent details (`P14-07`):** Added `status_history`, `job_url`, `source` (`--found-on`), `salary`, `files_sent`, and `cv_version` to the tracker (`tracker/db.py`, `tracker/repo.py`, `tracker/replies.py`, `cli_tracker.py`, `routes_tracker.py`, `tracker.html`, `mcp_server/service.py`), with `tailrd tracker show <id>`, `tailrd tracker replies` (reply rates per job board and CV version), and `record_sent_answers` / `tailrd tracker sent-answers` (`essays/store.py`, `essays/service.py`).
- **Interview chance from tracker results (`P14-08`):** Calibrated interview chance from your own tracker outcomes and renamed the previous keyword estimate to **Keyword match** (`scoring/interview.py`, `scoring/recommendation.py`, `scoring/report.py`, `models/analysis.py`).
- **Cover-letter rewrite & `needs_edit` guard (`P14-07`):** Added letter-only regeneration (`pipeline.py` `rewrite_letters()`, `tailrd job letter <id>`, MCP `rewrite_cover_letter`, Web UI button on `jobs_report.html`) and flagged plain-template letters with `needs_edit` so they are never sent as-is.
- **Email drafts (`P14-08`):** Added follow-up, thank-you, and cold email drafting (`generate/email_writer.py`, `llm/prompts/email_write.md`, `tailrd tracker email <id> --kind ...`, MCP `draft_email`, Web UI on `answers.html` & `tracker.html`); Tailrd only drafts emails for you to send.
- **Profile check, portal fields & policy limits (`P14-07`):** Added `profile/check.py` (`tailrd profile check` and `/profile` warnings for missing numbers, unproven skills, and outdated facts), extra portal-only profile fields (`models/profile.py`, `profile_forms.py`, `profile_view.py`, `profile/documents.py`), and standing job-limit rules (`salary_floor_eur`, `max_german_level`, `max_years_required`, `phd_positions`) in `.agents/policy.json`, `scripts/hooks/policy.py`, `AGENTS.md`, and `SKILL.md`.
- **Docs & tests:** Simplified `README.md` in plain words (including updated Gmail defaults `10` days / `primary,updates,spam,trash`), updated `docs/Architecture.md`, `docs/Design.md`, `docs/Tasks.md`, and `docs/Memory.md`, made `tests/unit/test_api_search.py` date-independent, and added comprehensive test coverage across `tests/unit/` and `tests/integration/`.

## 0.35.2 (2026-12-16)

- Added **Regenerate** (per answer) and **Regenerate all** (batched up to 15 per AI call) for saved application answers:
  - Added in-place `AnswerSheetStore.replace_many()` (`essays/store.py`) and `regenerate_answers()` (`essays/service.py`), preserving answer IDs, order, creation timestamps, character limits, and candidate notes while clearing `edited=False`.
  - Added `POST /answers/regenerate` (`routes_answers.py`), `POST /jobs/{sid}/report/question/regenerate` (`routes_generate.py`), and confirmation-guarded **Regenerate** / **Regenerate all** buttons on both `answers.html` and `jobs_report.html` (disabled when AI is unavailable).
  - Added unit and web integration tests in `tests/unit/test_essays.py`, `tests/integration/test_answers_web.py`, and `tests/integration/test_apply_web.py`.
- Added a compact **Refresh** icon button to the Applications tracker toolbar (`tracker.html`, `app.css`, `app.js`, `tests/unit/test_tracker_ui.py`) wired into live search (`data-live-refresh`) to reload the table, status filter counts, **In progress** list, and **Time to follow up** reminders in place while preserving active search, filter, sort, and page.
- Renamed the **Drafts** fold heading to **In progress** with clearer `ready to apply` / `unfinished` counts (`_drafts_card.html`, `tour.js`, `tests/unit/test_drafts.py`, `tests/unit/test_applications_and_steps.py`, `tests/integration/test_apply_web.py`).
- Mapped common English and German status words (such as `sent`, `beworben`, `Vorstellungsgespräch`, `Zusage`, `Absage`, `zurückgezogen`) during tracker CSV import (`tracker/export.py`, `tests/unit/test_tracker_extras.py`).

## 0.35.1 (2026-12-15)

- Added a calendar date & time picker (`<input type="datetime-local">`) for **Remind me on** in the Applications tracker (`tracker.html`, `home.html`, `app.css`, `app.js`, `models/application.py`, `tracker/db.py`, `tracker/repo.py`, `routes_tracker.py`, `api/main.py`):
  - Auto-migrated `follow_up_at` alongside `follow_up_on` for time-aware due checks, chronological sorting, and time-preserving snoozing while staying backward-compatible with plain `YYYY-MM-DD` inputs.
  - Defaulted reminders to **+7 days** (date + time) both on the backend and live in the UI picker whenever status changes to **Applied** or **Interview**, while preserving any manually chosen date/time or explicit clear.
  - Added unit and Playwright browser tests in `tests/unit/test_tracker_extras.py` and `tests/integration/test_a11y.py`.
- Added a **Demo video** section with a real Home UI preview thumbnail (`docs/assets/demo-preview.png`) to `README.md`.

## 0.35.0 (2026-12-14)

- Full Web UI redesign (PR #1):
  - Collapsible summary rows (`.fold`, `_fold.html`, `_icons.html`) across Settings, Options, Profile, Report, and Applications showing each section's current value at a glance, with tab-scoped open state (`sessionStorage`) and auto-open on validation errors, hash links, or tour steps.
  - Redesigned Home hero (`Tailored to the role. True to your work.`) with Blender-rendered Tailrd CV/letter artwork (`scripts/ui_art`, `static/art/home.webp`), single box for a job ad or lone link (`jd/intake.py` fetches lone pasted URLs automatically), roomier job textarea, side-by-side Reminders & Drafts, recent sent applications excluding drafts, and Home reminder "Done" staying on Home.
  - Green page head, single white/dark sheet per page, amber primary CTA, line icons, and Barlow UI font (`OFL-Barlow.txt`, replacing IBM Plex Sans/Serif while keeping IBM Plex Mono for code/paths).
  - Error pages now offer **Try again** (`lastSubmit` / `[data-retry]` in `app.js`), resending the exact failed request including uploaded files.
  - Report puts fit & files first, followed by live preview and collapsible detail rows, restoring ruled list styling for missing keywords; Applications moves CSV import/export into one compact menu; `/answers` **Saved by job** fold spans full width; fixed `.sticky-actions` top spacing above action bars on `/profile/add/*` forms.
  - Streamlined the guided tour to 12 non-overlapping steps with an elevated, high-contrast tour card, viewport clamping (avoiding overflow/overlap on compact screens), and tight heading spotlights on `/answers` and `/roles`.
  - Removed the remaining CLI `tailrd demo` command and `output/demo` special-casing across `cli.py`, `cli_apply.py`, `output/mirror.py`, guardrail policies/ignores, `README.md`, `AGENTS.md`, and docs.
  - Updated `README.md`, `docs/Design.md`, `docs/Architecture.md`, and test coverage (`test_intake.py`, `test_a11y.py`, `test_fonts.py`, `test_tracker_ui.py`).

## 0.34.8 (2026-12-14)

- Reused previously saved per-job answers when continuing an unfinished job with `tailrd apply --draft <id>` (`cli_apply.py`, `cli_job.py` `ask_gap_questions(handled=...)`), skipping questions already answered for that job, with integration coverage in `tests/integration/test_cli_apply.py` and updated `docs/Tasks.md` (`P14-05`, `P14-06`) / `docs/Memory.md`.

## 0.34.7 (2026-12-14)

- Expanded DE/EN humanizer rules (`banned_de.yaml`, `banned_en.yaml`, `generate/humanizer.py`) and writing prompts (`cv_write.md` v8, `letter_write.md` v5, `answer_write.md` v4, `answer_write_batch.md` v2) to catch Wikipedia's *Signs of AI writing* / *Anzeichen für KI-generierte Inhalte* (puffed-up significance, promotional phrasing, AI vocabulary, negative parallelisms, narrator hype, vague attributions, chatbot talk, hedges, German semicolons, and leftover markup/placeholders), with unit coverage in `tests/unit/test_letter_humanizer.py`.
- Added unfinished-job resumption for CLI and MCP agents (`tailrd job open`, `tailrd apply --draft <id>`, MCP `open_jobs` + `JobAnalysis.source_url`, and Step 1b in `SKILL.md` / `AGENTS.md` to finish `draft` applications before searching for new roles), with integration coverage in `test_cli_apply.py` and `test_mcp_server.py`.
- Made PDF text extraction and golden PDF tests cross-platform across Linux/FreeType, Windows/DirectWrite, and macOS/CoreText (`render/pdf.py`, `tests/golden/test_golden_pdfs.py`):
  - Passed `x_tolerance_ratio=0.18` in `analyse_pdf()` so tracked uppercase headings (`minimal_centered`) extract cleanly without per-letter splitting.
  - Extracted two-column CV layouts (`modern_two_column`, `dark_sidebar`) column-by-column and normalized mid-word URL wraps in `flow()`.
  - Allowed ±1 OS font-metric line-wrap vertical shift (`LINE_WRAP_TOLERANCE_MM = 6.0`) for anchors and flow-positioned signatures while keeping horizontal alignment (`1.5 mm`), vertical ordering, and column spacing checks strict.
- Fixed Windows `MAX_PATH` failures during atomic output writes (`fsutil.py` short `.tailrd-` temp file prefix; `output/writer.py` word-boundary archive role-suffix cap on Windows) and updated `test_tracker_ui.py`, `test_a11y.py`, and `test_apply_web.py` for the collapsible Drafts card and expanded German humanizer rules.

## 0.34.6 (2026-12-14)

- Guarded trailing conditional interview/offer clauses in `mail/classify.py` (`_CONDITIONAL_AFTER`, e.g., `"will be in touch to arrange an interview if your application aligns..."`), so application receipts with future conditional interview phrasing classify as `receipt` rather than `interview`, with regression coverage in `tests/unit/test_mail.py`.

## 0.34.5 (2026-12-14)

- Expanded English rejection detection rules in `mail/classify.py` to match progressive forms (`won't be proceeding/moving/continuing/...`) and object-phrase variants such as `"continue the selection process with other candidates"`, with regression tests in `tests/unit/test_mail.py`.

## 0.34.4 (2026-12-14)

- Improved Gmail reply scanning, matching, and folder settings:
  - Prefer rendered HTML email bodies (`text/html`) over stripped `text/plain` fallbacks in `mail/gmail.py` (with zero-width character stripping), catching LinkedIn and modern ATS rejection/update cards previously missed.
  - Strip appended job-recommendation footers (`"Top jobs looking for your skills"`, `"Recommended jobs"`, `"Passende Jobs"`, etc.) before classification and matching (`mail/classify.py`, `mail/match.py`) and skip dedicated job-alert senders (`jobalerts-noreply@`).
  - Hardened company & job-ID matching (`mail/match.py`, `mail/service.py`): expanded generic tokens (`machine`, `learning`, `reply`, etc.), required contiguous phrase matching for multi-word company names, required digit-bearing non-year ATS reference codes in `is_searchable_job_id()`, held direct `draft -> rejected` transitions for review, and deduplicated `Pending review` to at most one decisive proposal per application.
  - Reordered Gmail folders canonically to **Primary → Updates → Spam → Trash → All Mail**, changed default lookback window from 30 to **10 days** (`primary,updates,spam,trash` default), added a shared 5-tile folder picker with presets (**Recommended**, **Include archive**, **Inbox only**) across `/tracker/mail` and `/settings`, and added one-click **Save as default** (`POST /tracker/mail/defaults`, plus `formaction` support in `app.js`).

## 0.34.3 (2026-12-14)

- Removed Web UI Demo page (`/demo`, `routes_demo.py`, `demo.html`) and replaced demo links in the footer, Home, and New application pages with **Take the tour** (CLI `tailrd demo` remains available).
- Enhanced **Take the tour** (`tour.js`, `app.css`, `answers.html`):
  - Updated all 13 steps with scannable bullet highlights covering every feature (dropdown navigation with live Apply-menu preview, multi-profile & local-only EEO fields, Photo & signature, 4-step tailoring, open-ended Application answers with batching & `#number` jump, Best-fit roles & Master CV, Applications tracker with live search, collapsible Drafts, CV compare, Gmail check, and CLI/MCP automation).
  - Added clickable progress bars with live hover/focus step preview to jump directly across pages, section labels, and a top-right close button.
- Linked draft `#number` and job titles in `_drafts_card.html` to `/tracker?q=%23<id>` to jump straight to that application in the tracker.

## 0.34.2 (2026-12-13)

- Unified Drafts section & live tracker counters:
  - Aligned the Drafts section on Applications tracker (`/tracker`), Home (`/`), and New application (`/jobs/new`) with tracker `status == "draft"` applications (`Ready to apply`), while still listing unfinished un-generated jobs without double-counting (`jd/drafts.py`, `pipeline.py`, `_drafts_card.html`).
  - Clicking **Continue** on a tracked draft application that has generated PDFs now restores its run deterministically from disk (zero AI calls) and opens directly on **Fit report & PDFs** (`/jobs/{sid}/report`), even after a restart (`pipeline.py`, `routes_tracker.py`).
  - Added `Cache-Control: no-store` on dynamic HTML pages (`main.py`), refreshed `#status-filter` counts and Drafts card during live search, and kept live search active after form POSTs (`app.js`).
- New local-only Personal profile fields (`models/profile.py`, `profile/choices.py`, `profile_forms.py`, `profile_view.py`, `profile/documents.py`):
  - Added optional **Race / ethnicity** (with full EEO definitions) and **Number of children**, stored strictly locally (never sent to LLMs or MCP) and exposed in `tailrd profile portal-fields`.

## 0.34.1 (2026-12-13)

- UI polish for Applications tracker and Application answers:
  - Made the Drafts section collapsible (`_drafts_card.html`), collapsed by default with tight spacing on `/tracker` (`tracker.html`, `app.css`) while staying open by default on Home and New application.
  - Styled the tracker jump results scrollbar (`.tracker-jump-list`) to match the theme's thin custom scrollbars (`app.css`).

## 0.34.0 (2026-12-13)

- Open-ended application answers ("Tell us more") & folder-backed persistence (`src/tailrd/essays/`):
  - New standalone `/answers` page (`routes_answers.py`, `answers.html`) to draft, review, edit, save, and copy truthful answers for any company and role using the active profile, confirmed answers, optional job posting/URL, optional character limit, and optional user notes.
  - Answers are saved strictly as `answers.json` and `answers.md` inside each job's output folder (never in `data/tailrd.db`) and survive document regeneration.
  - Live and server-side tracker match suggestions across all application statuses (`draft`, `applied`, `interview`, `offer`, `rejected`, `withdrawn`) so answers can be tied directly to that application's folder; searchable tracker jump supports `#number` (e.g. `#12`), company, role, and status (`/answers/open`, `/answers/lookup.json`).
  - Multi-question batching in a single AI request (`write_answers_batch`, `answer_write_batch.md`) available on `/answers`, Fit report & PDFs (`/jobs/{sid}/report`), CLI (`tailrd job answer` with repeatable `-q`), and MCP (`write_application_answer`, `list_application_answers`, `update_application_answer`).
  - Unified the Fit report & PDFs questions section with folder storage, in-place editing, live character counter, and live clipboard copy.
- Compact dropdown navigation bar (`base.html`, `app.css`, `app.js`):
  - Grouped header navigation into `Home`, `Apply` dropdown (`New application`, `Applications`, `Application answers`, `Job search`, `Gmail replies`), `Profile` dropdown (`My profile`, `Best-fit roles & Master CV`, `Photo & signature`), and `Settings`, plus an `Answers` quick action on every tracker row.

## 0.33.2 (2026-12-13)

- Cross-platform lifecycle hooks for Antigravity, Claude Code, and `mise` (Windows + macOS/Linux):
  - Fixed `.agents/hooks.json` to invoke `python3 ../scripts/hooks/guard_command.py` and `python3 ../scripts/hooks/post_edit_check.py`, matching Antigravity's `.agents/` working directory and avoiding `cmd /c` quote/slash failures on Windows while working via `mise` shims or system `python3` across platforms.
  - Added `mise exec` fallback (after project `.venv`) to `scripts/hooks/run_python.sh`, `scripts/hooks/run_python.cmd`, `scripts/hooks/run_mcp.sh`, and `scripts/hooks/run_mcp.cmd`.
  - Updated `tests/unit/test_agent_hooks.py` to test Antigravity's `.agents/` working directory and live hook execution on the current platform, and to locate POSIX `sh` (including Git Bash on Windows) for the Codex hook test.

## 0.33.1 (2026-12-11)

- Smarter additional-document attachments (`.agents/skills/tailor-application/SKILL.md`, `AGENTS.md`):
  - Agents attach documents requested by a portal slot *or* by the posting text (into a general "Other documents" slot when there is no dedicated one).
  - New EN/DE slot table (transcripts/Notenspiegel, degrees, Zeugnisse, references/Arbeitszeugnisse, training, work permit/Aufenthaltstitel, enrollment) so files are matched by what they are, not one word in their name.
  - Permits/IDs only for a permit slot or an explicit request; enrollment certificates only when requested or for student roles; slot limits respected; every attachment reported per slot, and missing documents are never faked.

## 0.33.0 (2026-12-10)

- Document choices on every apply request:
  - New automation preferences `cv_format` (`ask` | `resume` | `cv`), `include_photo` and `include_signature` (`ask` | `yes` | `no`), all `ask` by default, in `scripts/hooks/policy.py`, `.agents/policy.json` and `.agents/policy.local.example.json`.
  - Agents ask once at the start of each apply request (one job or a batch): one-page resume or full CV, and photo / signature only when the profile stores them. Documented in `.agents/skills/tailor-application/SKILL.md`, `AGENTS.md` and `README.md`.
  - MCP `generate_application` accepts `photo` and `signature`; a posting that asks for no photo never gets one. `profile_summary` (and `tailrd profile summary`) report `has_photo` / `has_signature` without sharing the images. `analyse_job` returns `no_photo_requested`.

## 0.32.8 (2026-12-10)

- Clickable Playwright browser on WSLg:
  - Added `.agents/playwright-mcp.json` (`launchOptions.args: ["--ozone-platform=x11"]`) and passed it with `--config` from every project MCP config (`.mcp.json`, `.cursor/mcp.json`, `.vscode/mcp.json`, `.codex/config.toml`). Chromium now draws through X11 instead of native Wayland, where WSLg often ignored clicks on tabs and toolbar buttons. Other platforms ignore the flag.
  - Updated the user-level MCP example and WSL notes in `README.md`.

## 0.32.7 (2026-12-09)

- Agent search criteria choice (`search_criteria` automation policy):
  - Added `search_criteria` (`ask` | `saved` | `profile`, default `ask`) to `scripts/hooks/policy.py`, `.agents/policy.json` and the documented `.agents/policy.local.example.json`, so agents ask once per session whether to search with the user's saved search preferences (`tailrd search prefs`) or to derive criteria from the profile; with no saved preferences the profile is used without asking.
  - Updated `.agents/skills/tailor-application/SKILL.md` (Step 0 table, Step 3 criteria rules: saved sets used exactly, never widened; language scope and tracker skip list always apply), `AGENTS.md` and `README.md`.
  - Clarified the `allow_file_uploads: false` note: files are attached in the user's own browser, since the agent's Playwright browser blocks file dialogs.

## 0.32.6 (2026-12-09)

- Playwright file-upload hand-over guidance:
  - Updated `.agents/skills/tailor-application/SKILL.md` and `README.md` to clarify that the agent always performs file uploads itself (since Playwright intercepts native file dialogs), handles any parked `"File chooser"` state with `browser_file_upload`, and uses `tailrd profile docs --add <file>` for user-supplied extra files.

## 0.32.5 (2026-12-09)

- Optional experience inclusion tag (`Experience.include`):
  - Added `include: Literal["always", "if_relevant"] = "always"` on `Experience` (`src/tailrd/models/profile.py`) and `EXPERIENCE_INCLUDE` choices (`src/tailrd/profile/choices.py`), keeping all existing profiles backward-compatible.
  - Added an **Include in CV** dropdown (`Always include` / `Only if relevant to the job`) on Experience cards in the Web UI (`profile_forms.py`, `profile_view.py`, `_card_fields.html`), `[only if relevant]` badges in `tailrd profile show`, and `"include"` in `tailrd profile portal-fields`.
  - Updated `build_ledger()` (`llm/payload.py`), `cv_write.md` (v7), `letter_write.md` (v4), `cv_writer.py`, and `letter_writer.py` so optional experiences are included only when relevant (in both AI and no-AI/strict runs) and any omitted optional roles are transparently noted in the report.
  - Added unit tests in `tests/unit/test_cv_writer.py` and `tests/unit/test_api_profile.py`.
- Gmail classifier hedged-offer guard (`src/tailrd/mail/classify.py`):
  - Added `_is_hedged()` checks on offer mentions (`offer letter`, `job offer`, `Arbeitsvertrag`, `Zusage`) plus explicit `"offer you the/a/this position/role/job"` matching so hiring-process overviews inside receipts (e.g., *"details will be set out in your offer letter"*) are classified as `receipt` rather than `offer`; covered in `tests/unit/test_mail.py`.
- Agent hard-stop hand-over workflow:
  - Updated `.agents/skills/tailor-application/SKILL.md`, `AGENTS.md`, `.cursor/rules/tailrd.mdc`, `.github/copilot-instructions.md`, and `README.md` so login/2FA, CAPTCHA/anti-bot, and unanswerable required questions park the filled tab for user hand-over while moving on to the next application, then resume and submit once cleared.

## 0.32.4 (2026-12-09)

- Standard CV layout pairing by language (`pipeline.cv_layout_for`):
  - Mapped the standard CV pair (`lebenslauf_de` for DE, `international_en` for EN) to follow the target document language in `src/tailrd/pipeline.py`, so bilingual runs never render an English CV in the German layout (or vice versa) while custom layouts such as `modern_two_column` and `ats_safe` remain cross-language.
  - Updated pipeline layout tests in `tests/integration/test_pipeline.py`.
- Agent skill layout defaults:
  - Updated `.agents/skills/tailor-application/SKILL.md` so agents omit `layout` and `letter_layout` unless the user specifies one, letting Tailrd pick the language-appropriate defaults automatically.

## 0.32.3 (2026-12-09)

- Separate `first_name` and `last_name` fields on `Contact`:
  - Added `first_name`, `last_name`, and `split_full_name()` to `Contact` (`src/tailrd/models/profile.py`) with automatic `full_name` synchronization so existing profiles, CV/cover-letter layouts, golden PDFs, and privacy checks stay backward-compatible.
  - Updated the Web UI Contact card & import review screen (`profile_view.py`, `profile_forms.py`, `review_form.py`), CLI edits (`profile/edit.py`), CV parser (`profile/parser.py`), and `tailrd profile portal-fields` (`profile/documents.py`) to use explicit first and last name fields.
- Browser priority in agent skill & docs:
  - Updated `.agents/skills/tailor-application/SKILL.md` and `README.md` to prefer **Claude in Chrome** (`claude --chrome`) on native Windows/macOS/Linux when available and fall back to local Playwright MCP on WSL.

## 0.32.2 (2026-12-09)

- Profile onsite / hybrid work preference (`extras.work_mode`):
  - Added optional `work_mode` field to `Extras` (`src/tailrd/models/profile.py`) with preset choices (`WORK_MODE` in `src/tailrd/profile/choices.py`), Web UI **Application details** card & edit dropdown (`profile_view.py`, `profile_forms.py`), fact ledger (`llm/payload.py`, included when set), and `tailrd profile portal-fields` (`profile/documents.py`).

## 0.32.1 (2026-12-08)

- Local automation policy template & agent config schema checks:
  - Added `.agents/policy.local.example.json` documenting all per-machine automation options (`job_search`, `review_panel`, `submission_mode`, `allow_file_uploads`, `auto_upload_additional_docs`, `follow_up_days`) and updated `README.md` to point users to it.
  - Added 6 schema-validation tests in `tests/unit/test_agent_hooks.py` covering Claude Code, Codex, Cursor, Antigravity, MCP configs, and `.agents/policy.local.example.json`.

## 0.32.0 (2026-12-08)

- Multi-agent automation, instructions, skills & MCP configs:
  - Added canonical root `AGENTS.md` plus thin adapters (`CLAUDE.md`, `GEMINI.md`, `.github/copilot-instructions.md`, `.cursor/rules/tailrd.mdc`) and privacy indexing ignores (`.cursorignore`, `.geminiignore`).
  - Added the progressive-disclosure `tailor-application` skill (`.agents/skills/tailor-application/SKILL.md`, `.claude/skills/tailor-application/SKILL.md`) covering profile-first auto-discovery, credit-aware web search, secondary language-level caps, ask-once 3-reviewer panel & submission modes (`review` vs. `autopilot`), default file uploads, additional documents, and automatic tracking.
  - Added portable workspace MCP configs (`.mcp.json`, `.cursor/mcp.json`, `.vscode/mcp.json`, `.codex/config.toml`) backed by repo-root launchers (`scripts/hooks/run_mcp.sh` / `.cmd`) for Tailrd and Playwright browser automation.
- Declarative guardrail policy & cross-agent lifecycle hooks:
  - Added `.agents/policy.json` (with git-ignored `.agents/policy.local.json` overrides) and stdlib-only hook engine (`scripts/hooks/policy.py`, `guard_command.py`, `post_edit_check.py`, `run_python.sh` / `.cmd`) wired into `.agents/hooks.json`, `.claude/settings.json`, `.codex/hooks.json`, and `.cursor/hooks.json`.
  - Enforces safe command allowlists, blocks destructive commands and direct `.env`/raw `data/`/`output/` access, protects guardrail/MCP configs with confirmation prompts, auto-formats Python via Ruff, enforces `TID251` (`GuardedLlmClient`), validates JSON/YAML, and scans for leaked secrets.
- Portal auto-fill, additional documents, upload staging & company de-duplication:
  - Added privacy-filtered `tailrd profile summary [--json]` (shared `redact_personal()` in `llm/payload.py`, plus saved-answers inclusion in MCP `profile_summary`).
  - Added `tailrd profile portal-fields [--json]`, `tailrd profile docs [--add <file>]`, `TAILRD_EXTRA_DOCS_DIR` (`config.py`, `.env.example`, Settings API & Web UI), `ProfileStore.documents_dir`, and `src/tailrd/profile/documents.py` (strictly local, never sent to `GuardedLlmClient`).
  - Added `tailrd tracker stage-files <app_id> [--lang] [--doc] [--all-docs] [--clean]` (marker-guarded workspace staging under `.playwright-mcp/upload/` for browser uploads across local `output/` and WSL `TAILRD_LINK_DIR`).
  - Added `tailrd tracker check [COMPANY...]` and MCP `tracker_check_companies` (`src/tailrd/tracker/lookup.py`, shared `company_key()` reused by `search/verify.py`) so agents skip employers already in the tracker.
- Tests & UI/golden stability:
  - Added unit tests for agent hooks/configs (`test_agent_hooks.py`), portal fields & upload staging (`test_portal_documents.py`), and tracker company lookup (`test_tracker_lookup.py`), plus accessibility, pipeline, MCP, and golden PDF test updates.

## 0.31.0 (2026-12-08)

- Humanizer & anti-cliché checks for CVs and cover letters:
  - Expanded EN/DE banned-phrase and AI-cliché lists (`src/assets/humanizer/banned_en.yaml`, `banned_de.yaml`) with per-rule `cv` scoping so technical words stay allowed in CVs.
  - Added `scan_cv()` in `src/tailrd/generate/humanizer.py` and integrated style-flag checking into `cv_writer.py`'s repair loop (`CvRun` asks the model to reword flagged stock phrases and emits per-line style notes via `Flag.message()`).
  - Surfaced per-sentence style notes directly in run warnings for both CV and cover letter (removing duplicate style-point listing from `analysis.md`) and tightened the letter sentence-rewriter prompt.
- Writing & review prompts:
  - Updated `cv_write.md`, `letter_write.md`, `answer_write.md`, `answer_suggest.md`, and the review-panel critic prompts (`review_ats.md`, `review_hiring_manager.md`, `review_recruiter.md`) to steer away from AI/template clichés, prefer concrete verbs and examples, and catch generic/AI-sounding phrasing.
- Error page & report UX:
  - Improved `JdFetchError` handling (`src/tailrd/jd/fetcher.py`, `src/tailrd/errors.py`, `src/web/templates/error.html`): clearer timeout guidance, persistent error reason under the page heading (`data-error-message`), and link-specific copy-paste hint that hides the unrelated "Switch AI model" button on fetch errors.
  - Made the report warnings banner (`src/web/templates/jobs_report.html`) a collapsible `<details>` block that stays open for 3 or fewer notes and starts folded for longer lists.

## 0.30.0 (2026-12-07)

- Follow-up reminders on `/tracker`:
  - Added **Done all** and **Snooze all 7 days** to the "Time to follow up" panel (`POST /tracker/follow-up/all`). They only change the listed applications that are still due, and Done all asks for confirmation.
  - Restyled the panel with a summary bar (count, "Show them in the table") and compact pill buttons with icons, including the per-row Done and Snooze.
  - The panel stays open and in view after any Done or Snooze.
  - Each `#id` in the panel, and "Show them in the table", fills the search with exactly those applications (for example `#1-3, #5`).
  - Clicking a desktop follow-up notification now opens the Applications table with only the due application(s) instead of the whole list.
- Take the tour and Demo & Guide:
  - The tour has 13 steps (new: Roles, tracker search, Gmail/CSV/reminder actions, Desktop notifications) and repositions its highlight once per frame on scroll and resize.
  - The Guide page has 8 steps and now covers Roles, Job search, multiple profiles, tracker search, reminders, Gmail check, CSV and notifications.

## 0.29.0 (2026-12-07)

- WSL / Windows destination as final output directory (`TAILRD_LINK_DIR`):
  - When `TAILRD_LINK_DIR` is set, Tailrd writes application outputs and Master CVs directly to that destination instead of duplicating them in local `output/`.
  - Added `sync_and_clean_output()`, `start_background_sync()`, and `resolve_run_dir()` in `output/mirror.py`: setting or re-entering `TAILRD_LINK_DIR` syncs any existing non-demo files from local `output/`, rebases matching tracker `run_dir` paths in `data/tailrd.db`, and cleans local `output/` (running in a background thread for large folders so `tailrd serve` starts immediately). Clearing `TAILRD_LINK_DIR` switches back to local `output/`.
  - Demo runs (`tailrd demo`, `/demo/run`) keep `link_dir=""` so demo files stay isolated in `output/demo/`.
  - Updated tracker file serving, draft resume, CV diff, Master CV listing/downloads, and Settings/Report UI wording to use `effective_output_dir` and `resolve_run_dir()`.
- Personal details:
  - Added local-only **Veteran status** (`veteran_status`) to `Profile.personal`, `/profile`, and the edit card (included since `127a94b`).

## 0.28.0 (2026-12-05)

- Applications tracker & Home UX:
  - Added `updated_at` and `applied_at` timestamps (auto-migrated in `data/tailrd.db`, included in CSV export/import and sorting) and live search / filtering on `/tracker`.
  - Formatted **Applied**, **Follow-up**, **Updated**, and draft **Saved** columns in compact, locale-aware two-line date/time cells using the user's browser locale and time zone (with relative due/overdue hints on open Follow-ups).
  - Updated Home (`/`) **Recent applications** to display the latest **5** applications (up from 3).
- Gmail tracker check accuracy & folders:
  - Added Gmail **Updates** (`category:updates`) and optional **All Mail** (`\All`) folders, per-folder body download budgets with cross-folder deduplication, newest-first fetching, and HTML fallback when `text/plain` parts are empty stubs.
  - Hardened EN/DE classification (tightened rejection negation/active-review guards for Cohere/Mistral receipts, moved bulk alert filtering to subjects only so Indeed/JOIN/Personio receipts with recommended-jobs footers aren't dropped, and added Cloover/Personio/JOIN receipt phrases).
  - Hardened company matching (whole-word matching only, sender-required guard for generic words like `develop`, matching across all tracked apps before skipping closed ones, and distinctive body matching for third-party ATS portals) plus `--explain` on `tailrd tracker scan-mail`.
- Personal details:
  - Added optional local-only **Gender**, **Sexual orientation**, and **Disability** fields to `Profile.personal`, the `/profile` view, and the edit card (never sent to any LLM and excluded from CVs).
- Tests:
  - Fixed `test_sync_is_incremental_and_removes_stale_docs` in `tests/unit/test_rag.py` so it passes both with and without optional `sqlite-vec` (`tailrd[rag]`) installed.

## 0.27.0 (2026-12-04)

- Read-only Gmail tracker check (`src/tailrd/mail/`):
  - Connects to Gmail over read-only IMAP (`EXAMINE` + `BODY.PEEK`, zero extra dependencies) using a Google App Password (`TAILRD_GMAIL_ADDRESS`, `TAILRD_GMAIL_APP_PASSWORD`, `TAILRD_MAIL_SCAN_DAYS`, `TAILRD_MAIL_FOLDERS`).
  - Scans **Primary** (`X-GM-RAW "category:primary"`), **Spam** (`\Junk`), and **Trash** (`\Trash`) in any Gmail language, classifying DE/EN employer replies (`receipt`, `interview`, `offer`, `rejection`) locally with plain rules (email text never leaves the machine) and matching them to tracked applications by company, job reference, and role.
  - Highlights interview invitations or offers found in **Spam** or **Trash**, keeps pending scan results strictly in memory (no email metadata table in `data/tailrd.db`), and lets you auto-update or review and apply/dismiss matches in the Web UI (**Applications → Check Gmail**, `/tracker/mail`), Settings (`/settings`), CLI (`tailrd tracker scan-mail`), and `tailrd doctor`.

## 0.26.1 (2026-12-04)

- Configuration:
  - Documented all missing environment variables in `.env.example` (`TAILRD_LLM_MAX_ATTEMPTS`, `TAILRD_OLLAMA_NUM_CTX`, `TAILRD_ENGINE`, `TAILRD_REVIEW_PANEL`, `TAILRD_REVIEW_ENGINE`, `TAILRD_RAG_EMBEDDER`, `TAILRD_RAG_EMBED_MODEL`, and `TAILRD_RAG_BUDGET_CHARS`).

## 0.26.0 (2026-12-03)

- Optional AI integrations, each a pip extra; without them Tailrd works as before (design in `docs/Architecture.md`, section 15):
  - **MCP server** (`tailrd[mcp]`, `tailrd mcp`, stdio): 14 tools (analyse a job, answer questions, preview the payload, generate, fit report, tracker, layouts, job search, profiles), two resources and the `tailor_for_job` prompt. Every result passes the privacy filter; saving answers to the profile needs the user's confirmation; no delete tools. README explains the setup for Claude Code and Claude Desktop (including Windows with WSL).
  - **Search over your own facts** (`tailrd[rag]`): BM25 keyword search always, plus Ollama embeddings (`bge-m3`) when available. With a small model context the CV and letter get the most relevant facts (the report says how many lines were not sent; the preview shows the same subset). Earlier answers to similar questions are offered with a "Use this answer" button; similar earlier applications are listed for comparison. `tailrd rag status|rebuild|eval`; settings `TAILRD_RAG_EMBEDDER`, `TAILRD_RAG_EMBED_MODEL`, `TAILRD_RAG_BUDGET_CHARS`.
  - **LangGraph engine** (`tailrd[graph]`, `TAILRD_ENGINE=auto|classic|graph`): the run as a graph over the same steps (same documents and scores), and a job flow with pauses for questions and options, saved in `data/graph.db` so it resumes from another process (used by MCP). `tailrd graph` prints the diagrams.
  - **Review panel** ("Second opinions (AI, not scored)"): a recruiter, a hiring manager and an ATS reviewer comment on the finished documents when asked (options checkbox, `tailrd apply --review`, MCP `review`, default `TAILRD_REVIEW_PANEL`). Notes never change scores or documents; proposed wording is shown only if it passes the fact check. Runs as a CrewAI crew with `tailrd[crew]` (separate environment: it cannot be installed with `[mcp]`), otherwise with a built-in engine (`TAILRD_REVIEW_ENGINE`). CrewAI telemetry is off and its stored task outputs are cleared after every run.
  - `tailrd doctor` lists the optional parts, the search mode, the run engine and the review panel engine.
- Groundwork: ruff `TID251` bans framework model clients (LangChain chat models, LiteLLM, `crewai.LLM`) and provider SDKs, so nothing can bypass `GuardedLlmClient`; test tools in `tests/privacy_guard.py` (`no_network` fixture that also records swallowed attempts, `LeakRecorder`, `assert_no_personal_data`).

## 0.25.1 (2026-12-03)

- CV skills grouping:
  - Fixed `assemble_cv()` in `generate/cv_writer.py` so uncategorized profile skills join the trailing `Further skills` / `Weitere Kenntnisse` group whenever other chosen skills have categories, avoiding untitled skill rows.

## 0.25.0 (2026-11-30)

- Best-fit Roles advisor & Master CV generation (`/roles`):
  - Added `role_advisor.py` (`role_suggest` v1) and `/roles` Web UI to analyse the active profile ledger (no personal data sent) and suggest 5–8 best-fit roles with English/German titles, fit level, seniority, reasoning, matching skills, CV focus areas, and gaps to watch.
  - Added per-role **Master CV generation** in German & English (or single language), with layout, one-page, photo, signature, **Include certifications**, and editable Word (`.docx`) options, showing generated PDFs and `.docx` links inline inside each role card (`Master CV ready`).
- Strict English output purity & DE→EN skill translation:
  - Added `DE_TO_EN_SKILLS`, `translate_skill_to_en()`, and `looks_german()` in `skills.py` and updated `cv_writer.py`, `letter_writer.py`, `cv_write.md` (`v5`), and `letter_write.md` (`v2`) so German skills, category headings, and German posting terms are translated into English first and never leak into English CVs or cover letters (including optional `LetterDraft.subject_role`).
- Chronological CV ordering & automatic AI/ML + Agentic skills:
  - Enforced reverse-chronological ordering for Experience and Education across all CV layouts (`international_en`, `dark_sidebar`, `modern_two_column`, `executive_banner`, `pipeline.py`, `role_advisor.py`).
  - Automatically included and prioritized the candidate's own AI/ML and Agentic AI/LLM skill categories on tech/engineering roles (`_ensure_ai_skills()`).
- Application history filenames:
  - Updated archived/history filenames inside `output/<Company>/<Role>[_<JobID>]/` to `<FirstName>_<LastName>_<CV|CoverLetter>_<FullRole>[_DE|_EN].pdf` with word-boundary trimming (no mid-word cuts), while keeping upload-ready filenames in `output/<Company>/` unchanged.

## 0.24.1 (2026-11-26)

- PDF upload compatibility:
  - Added `sanitize_pdf()` in `render/pdf.py` (called from `ChromiumRenderer.render()` with `tagged=False`) to strip `/StructTreeRoot`, `/MarkInfo`, `/ViewerPreferences`, and `Chromium` / `Skia/PDF` metadata, and rename `/AA…+` subset font prefixes so strict enterprise upload scanners (e.g. SAP SuccessFactors / WAF rules) do not block generated PDFs.

## 0.24.0 (2026-11-26)

- Header & navigation:
  - Replaced the static header profile badge with an inline **Profile** switcher dropdown (`#header-profile-select`) that switches profiles in place and stays on the current page.
  - Removed the `· remote` label from the header AI provider badge for cloud providers (keeping `· local` for local providers).
  - Removed `New job` from the main header navigation and added an **Apply for a job** primary button in `/search`.
- Profile page UX:
  - Made every profile section collapsible with tighter vertical spacing and added **Expand all** / **Collapse all** icon buttons in the sticky `.profile-jump` bar (filtering or jumping to a section auto-expands it).
  - Removed the duplicate profile switcher dropdown, duplicate **Photo and signature** card, and **Danger zone** from `/profile` Tools, consolidating deletion with confirmation dialogs under **Tools → Profile → Manage profiles**.
- Applications tracker:
  - Made the **Time to follow up** alert collapsible by default (`Time to follow up (N applications)`).

## 0.23.0 (2026-11-22)

- Bilingual EN↔DE skill matching & verified skill translations:
  - Expanded EN↔DE skill equivalents in `skills.py` (`RELATED_GROUPS`) so ATS scoring and gap detection recognize common German/English engineering, data, IT, and business terms instead of flagging them as missing.
  - Added `SkillTranslation` (`skill_translations` on `CvDraft`, `cv_write` v3) with strict verification (`_verified_skill_labels`) so English profile skills can render in German/JD wording on German CVs without ever inventing or swapping unbacked technologies.
- Job search — Company type & cleaner preferences UI:
  - Added **Company type** filtering (`startup`, `scaleup`, `sme`, `enterprise`, `agency`, `public-research`) across models, search prompts (`job_search` v3, `job_search_company_sites` v2), verification, Web UI (`/search`), and CLI (`tailrd search save --company-type ...`).
  - Replaced the Company size UI filter with Company type in a flexible auto-wrapping `.filter-grid`.
  - Collapsed Search preferences by default (`Edit search preferences · <name>`), moved advanced filters/options into a nested **Advanced settings** collapsible block, and set default `max_results` to `15`.

## 0.22.0 (2026-11-19)

- Anthropic Claude 5.5 support:
  - Updated default Anthropic models in `config.py` and the Settings UI to `claude-sonnet-5-5` (write) and `claude-haiku-5-5` (extract).
  - Removed the deprecated `temperature` parameter from Anthropic Messages API and web search payloads, raised default `max_tokens` to `20000` so reasoning/thinking tokens do not truncate responses, and included `stop_reason` / block types in empty-answer error messages.
- Per-provider default timeouts:
  - Defaulted `TAILRD_LLM_TIMEOUT_S` to `300s` for Ollama and `120s` for remote providers (`gemini`, `openai`, `anthropic`) when unset or left empty in `.env`.
- Applications UI:
  - Added page-lock busy overlay (`data-lock-page`) to the **Continue** draft button in `_app_actions.html` so resuming a draft matches the rest of the UI instead of rendering inline inside the table row.

## 0.21.0 (2026-11-19)

- Ollama reliability & structured outputs:
  - Passed Pydantic JSON Schemas as Ollama's native `format` parameter (`_send_structured`) so local models follow strict schemas and cannot emit forbidden extra fields.
  - Wired `TAILRD_LLM_TIMEOUT_S` and added `TAILRD_OLLAMA_NUM_CTX` (default `8192`) into `OllamaClient` to avoid VRAM spillover and read timeouts on local GPUs.
  - Increased the web UI request abort ceiling to 15 minutes (`900000` ms) so longer local Ollama runs are not interrupted prematurely.
- CV skills:
  - Capped tailored CVs to at most 6 skill categories (`MAX_SKILL_GROUPS = 6`, up to 13 skills per category), prioritizing categories with the most job-description matches (strict mode still keeps all categories).

## 0.20.0 (2026-11-18)

- Job search:
  - Added direct search of companies' own career websites (`include_company_sites`, enabled by default) across small, medium, and large companies—including single-company ATS pages (Greenhouse, Lever, Ashby, Workday, Personio, SmartRecruiters, Recruitee, Teamtailor, Workable, etc.)—via a dedicated `job_search_company_sites` prompt.
  - Added optional **Company size** preferences (`small`, `medium`, `large`) in `/search` and `tailrd search save --company-size ...` (`--no-company-sites` to disable direct site search).
  - Strictly prioritized company career-site results ahead of job portals during both deduplication and result ranking.
  - Excluded jobs already applied to in the tracker (any status other than `draft`) from both live search results and cached `/search` views (`Already applied (#<id>)`).
- Notifications:
  - Clicking **Create CV only** now shows `"Your CV is ready"` instead of mentioning a cover letter, and **Save preferences** on `/search` no longer triggers a search-completion notification.

## 0.19.0 (2026-11-17)

- Browser desktop notifications (local-only via the Browser `Notification` API, no external push service):
  - Added a **Desktop notifications** card under Settings (`Off` / `Active` / `Blocked`, `Enable notifications` / `Turn off`, and `Send test notification`), stored per browser in `localStorage`.
  - Long-running tasks (CV/cover letter generation, document updates, AI answer writing, AI gap suggestions, job search, job analysis, CV import, and demo runs) notify when finished or errored while the Tailrd tab is in the background (`document.hidden`), plus an inline **Notify me when ready** prompt inside the busy banner when permission has not been set yet.
  - Added `GET /tracker/due.json` and periodic polling while any Tailrd tab is open to surface due follow-up reminders once per day per application, focusing Tailrd and opening `/tracker` when clicked.

## 0.18.0 (2026-11-17)

- Job search (optional, remote AI only): activates only when a remote AI provider (`gemini`, `openai`, `anthropic`) is ready and `Enable remote AI job search` is switched on in Settings. Save named search preference sets (roles, keywords, locations, separate remote-only locations, remote/hybrid/on-site, employment type, seniority, language, recency, company/site exclusions), auto-save on Search jobs, and delete any saved set from its inline trash icon.
- Sources & verification: searches via the active provider's web search tool (`google_search`, OpenAI `web_search`, Anthropic `web_search_20250305`) plus keyless public job boards (Arbeitnow, Remotive, Himalayas, Bundesagentur für Arbeit), verifies each link in plain code (`JobPosting` JSON-LD or page-text match, with blocked sites clearly marked or hidden), collapses long country-code lists into readable place names, and stops cleanly with a billing/plan notice (`PlanLimitError`) if a provider requires extra credits or lacks web-search access.
- Results UX & cache: caches only the latest search run (including filtered-out checks) in SQLite (replaced on each search and removed on Clear results), auto-scrolls to `#search-results` when search finishes, paginates past 20 results, stacks **Review & questions** (opening in a new tab with a themed loading screen) and **Open link**, and adds theme-matching scrollbars to both Job search and Applications tracker tables (`tailrd search ...` in the CLI too).

## 0.17.0 (2026-11-16)

- Report: removed the redundant `Score breakdown table` below the ATS score progress bars.
- Git workflow: added `.githooks/pre-push` to enforce branch naming on push (`main`, `dev-*`, `fix-*`, `feat-*`, `release-*`, `chore-*`).

## 0.16.0 (2026-11-16)

- While documents are written ("Create CV and cover letter", "Create CV only", "Add ticked keywords and regenerate", "Write answer") the whole page is locked: a centred card with a spinner, the elapsed time and the real steps sits on a dimmed layer, and nothing else can be clicked or reached with the keyboard until it is done.
- "Create CV only" next to "Create CV and cover letter" (and `tailrd apply --cv-only`): no cover letter is written, and the fit report is still made.
- No more files in the output folder itself. The PDF and Word copies to apply with now sit in each company's folder (`output/<Company>/CV_<Name>.pdf|.docx`, `CoverLetter_<Name>.pdf|.docx`), so several companies can be worked on at once. Each role still has its own folder with its PDFs, analysis and job text.

## 0.15.0 (2026-11-16)

- New look for the whole app (Swiss Editorial): one warm-paper background, one teal accent, ruled sections instead of boxed cards, IBM Plex Sans, Serif and Mono (bundled, so it still works offline) in place of Inter, numbered wizard steps, a large serif ATS score with thin bars, and light and dark themes that both pass the contrast checks.
- Generating documents shows the real steps as they happen (writing, rendering, saving) and the time so far, instead of a list that advanced on a timer.
- When the AI model cannot be used (Ollama not installed, not running, model not downloaded, or no API key), Home, New job, the CV import and Options say which it is and how to fix it, and leave the AI choice unticked. Tailrd no longer tries a missing Ollama model and then falls back.
- Home: the job form comes first, with Profile, AI model and Applications status beside it. Empty states for no applications, no profile and no questions say what to do next.
- Phones: tables become stacked rows with the column name before each value, buttons and inputs are at least 44 px high on touch screens, and no page scrolls sideways at 320 px.
- Report: file names carry a PDF or DOCX tag; next steps and interview preparation sit side by side. Error pages offer "Back and try again" and "Switch AI model".
- Guided tour for new users: "Take the tour" (on Home, the Demo page and in the footer) walks through Home, Profile, New job, Applications, Settings and the demo in ten short steps. Esc ends it.
- First visit: Home shows three steps (profile, job, documents) with "Set up profile" as the one main button, and explains a missing AI model in one place.
- Profile: skills, languages, links, certifications and interests are compact lists, one row per entry, and the search and section links stay at the top while you scroll.
- Long forms keep their main button (Create, Save answers, Save) in view at the bottom of the screen.
- Uploads (CV, profile JSON, photo, signature) are drop zones: drag a file onto them or click to choose; the chosen file name is shown.
- Delete and discard ask in the app's own confirmation box instead of the browser popup.
- Phones: the menu is one line that scrolls sideways and opens with the current page in view.


## 0.14.0 (2026-11-16)

- Cover letter: sentences with claims your facts do not back (numbers, tools or names that are only in the job posting) no longer stop the run. They are left out of the letter, the report says which, and only when nothing usable remains is the plain template letter used.
- Application questions: the fit report has an "Answers to application questions" card. Paste a question from the form and a character limit; Tailrd writes an answer from your facts and the posting within the limit, checks it like the letter, shows the length, and offers Copy and Remove. It needs an AI model.
- CV skills: "Further skills" ("Weitere Kenntnisse") is always the last heading; a profile heading of that name is merged into it.
- Applications import: rows already listed are skipped when company and role match and the job references are equal or one is empty; the same row twice in the file is added once.

## 0.13.0 (2026-11-13)

- Application folders: under the company folder each application has one folder named `<Role>_<JobId>` (just `<Role>` when the posting has no job id), without company name or timestamp. Every run of the same role (generate, adjust options, add keywords) rewrites that folder and removes files the new run no longer makes. File names inside are `CV_<Company>_<Role>[_<JobId>].pdf` and `CoverLetter_...`. Older timestamped folders are left as they are.
- Missing keywords: one form for all of them. Tick "I have this" on each keyword you have, fill in years, level, an optional skills heading and where it goes (this application only, or your profile skills), then one "Add ticked keywords and regenerate" button writes the CV and cover letter once.
- Applications: "Export applications (CSV)" (was "Download all as CSV") and a new "Import applications (CSV)" next to it. The import reads the exported format (columns company and role needed), skips entries already listed and keeps the order.

## 0.12.0 (2026-11-13)

- Another role at the same company is now its own application. A job reference was read out of ordinary words ("preferred" gave the reference "erred"), so two postings of one company shared a reference and the second replaced the first entry and draft. A reference now needs a colon or `#` after its label, or a digit in the value, and an application or draft is the same job only when the role matches as well (case, brackets and (m/w/d) are ignored).
- The role is part of the history folder and file names: `<Role>_<JobId>_<time>` for the folder and `CV_<Company>_<Role>_<JobId>_<time>.pdf` for the files.
- Missing keywords in the ATS card: open a keyword, choose "I have this" and give years, level and an optional skills heading. The skill goes either only into this application or into your profile skills, and "Add and regenerate" rewrites the CV and cover letter in the same run folder, replacing the old PDFs and Word files.

## 0.11.0 (2026-11-13)

- Review before saving is one interactive editor: every section (contact, links, summary, experience, education, projects, skills, certifications, languages, interests, application, personal and preference details) shows every field of every entry, all editable. Tick Remove on an entry to drop it, or add new entries to a section; one Save applies everything, and an error names the entry it belongs to. The separate overview, the old limited editor and the "upload your CV again" block are gone.

## 0.10.0 (2026-11-13)

- CV skills: every heading (for example Full Stack or AI/ML) shows at least 3 and at most 13 skills. A heading the job only touches with one or two terms is filled with your other skills of the same category, those the job mentions or your work backs up first. The AI prompt asks for the same. The old overall limit of 14 skills is gone; each heading is limited instead.
- Review before saving: a Back to profile button next to the heading and a section-by-section overview of every entry with all its fields (achievements with their numbers, dates, skill categories and levels, projects, certifications, links, application and personal details). The achievements box keeps your numbers (text | metric) instead of dropping them on save.

## 0.9.0 (2026-11-13)

- Profile: Export JSON downloads your whole profile as a file, and Import JSON loads such a file into the review page first, so nothing is replaced until you confirm. Use it for a backup or to move to another computer.
- Profile: an Add page lets you fill in several entries at once. "Add another entry" appends a blank set of fields (Remove drops it), and one Save stores them all; untouched extra entries are skipped and an error names the entry it belongs to.
- Profile: the Edit page of a section shows an "Editing" badge above the section name.
- Pages: a back-to-top button appears after scrolling.
- Applications: the View button and the detail page are gone. Status, reminder and note are changed in the opened row of the list; Continue and Delete stay in the Actions column of the Applications page.
- Home: "Recent applications" has no Actions column. The Profile page no longer has a "View saved JSON" button (Export JSON stays).

## 0.8.0 (2026-11-12)

- Profile: every Add page now has the same fields as the Edit page of that section (for example experience and education get full start and end dates, technologies and achievements; skills get years of use). Experience needs a start year.
- Profile: the Add page has "Add and enter another" to save an entry and stay on the form for the next one; "Done" returns to the profile.
- Output: the company folder of a run holds only the PDFs, the analysis and the job text. Word files are written to the main output folder only.

## 0.7.2 (2026-11-12)

- CV: a long skill-group label (such as "Agentic AI & LLM Systems") no longer sticks to its text. In the German layout the label column keeps its 6 mm gap (a padding rule was being overridden), and in the ATS-Safe and Centered layouts a long label gets its own line. The Word file does the same.

## 0.7.1 (2026-11-12)

- CV: a bold label with its text beside it (skill groups, personal data, languages) keeps a fixed label column and a gap; a long label wraps inside its column instead of eating the gap. The same holds in the Word file.
- CV: skills and keywords the job asks for that your own experience, education or projects already mention are added to the skills list automatically (at most 6, never anything you did not write about; not in the strict copy). With skill groups they appear under "Weitere Kenntnisse" / "Further skills".
- ATS formatting: a longer CV than usual for the job is advice only. Points are lost only for a near-empty last page; the page fit now drops the least relevant content to avoid one.

## 0.7.0 (2026-11-12)

- Word files now follow the layout you chose: same fonts (embedded in the file, so Word needs no install), colours, banner or side column, date column, photo and signature as the PDF. Cover letters keep their header, recipient block and DIN 5008 fold marks. ATS-Safe stays free of pictures.
- CV text: every label with a value is bold with a colon and a space (Telefon:, E-Mail:, Note:, Geburtsdatum:, skills and language labels); language names are written in the CV language (German CV: Deutsch, Englisch; English CV: German, English); the German layout's header no longer reserves empty space without a photo.
- Page use: a CV that leaves much of the last page empty gets a little more air between sections and lines and a slightly larger font, never more pages.
- ATS score: formatting and structure are full marks for a clean file in every layout. Headings in capitals count as headings. A layout with columns now shows a tip instead of losing points.
- Apply recommendation: the seniority line says what the job's level means, what your years of experience look like and how far apart the two are. The note about terms "counted through your profile" is reworded.
- Applications: the detail page lets you change the status, reminder and note, and no longer shows a View button.
- AI replies: small JSON slips from a model are repaired instead of failing.

## 0.6.0 (2026-11-12)

- AI replies: small JSON slips from a model (a missing or extra closing bracket, a trailing comma, a reply cut off at the end) are repaired instead of failing, so the cover letter is no longer replaced by the plain template for such a slip.
- Applications and Home: the action column is named "Actions" and holds Continue (drafts), View and Delete. View opens a detail page with the entry's facts and files. Delete asks for confirmation and removes only the list entry; the files in the output folder stay.
- Applications: the first column is a running row number (1, 2, 3, ...) instead of the database id, and continues across pages. Every column header sorts the list (click again to reverse; empty dates stay last); the sort is kept while searching, filtering and paging.
- ATS score: terms already backed by your profile (experience, education, skills, projects, confirmed answers) or written in similar words (SQL and PostgreSQL, automate and automating, containerization and containerisation) count as matched and are no longer listed as missing. The report shows them as "covered by your profile".
- Cover letter: the gap between the subject and the company or department is gone, and the recipient block no longer overlaps your contact details (DIN 5008 and standard English).
- Photo and signature are no longer limited to German documents: every CV layout except ATS-Safe (which stays image-free) and every letter layout accepts them in any language. The options page has separate signature choices for the CV and the cover letter (`--signature`, `--letter-signature`).
- Applications: draft rows have a Continue button (reopens the job's options); Home lists only the latest three applications in a compact table with the same button.
- Output folder setting (`TAILRD_LINK_DIR`): the complete output folder is now copied as real files instead of symbolic links (which produced empty files on some Windows shares).
- CV: a tailored CV shows at most the three projects that fit the job best; a strict copy keeps all of them.
- Options: a "Certifications" choice (on by default, `--no-certifications` on the command line); the page is laid out in two stacked columns without gaps.

## 0.5.0 (2026-11-12)

- CV content: a new setting (and per-application choice, `tailrd apply --cv-mode`) picks "Tailored to the job" (fresh summary, reworded relevant bullets, trimmed skills) or "Strict copy of my profile" (your own summary, every bullet and skill as saved, no AI model for the CV).
- Pages: when only the last lines, the date or the signature would land alone on a new page, Tailrd tightens font size and line spacing a little (each in small turns) to keep them on the previous page. Applies to the cover letter, one-page CVs and CVs that would spill by a few lines.
- Review & questions: every question is collapsed by default with a status badge (Answered, Skipped, AI suggestion); text answers use a text area, number questions a number field. When an AI model is available, "Suggest options with AI" adds up to three profile-backed answer options to each question (a message tells you how many); pick one or write your own. Options are dropped when they cannot be traced to your facts.
- Profile: one pencil and one bin icon per card (experience, education, project, skill, ...) instead of an Edit link per field. The pencil opens a form for the whole card. Cards now also show project links, notes, years of use, technologies and achievements with the numbers you added.
- Profile: new "EU work permit" and "Relocation" fields, with dropdowns for these, notice period, skill level, language level, marital status, preferred language and preferred CV layout. A stored value outside the list stays selectable.
- Jobs: reading the same job again (same text, link, or company and reference) continues its draft instead of making a second one. The four steps are links back to every level the job reached, including the one you left.
- Applications: the same job (same text, or same company and a real job reference) is one entry whatever its status; a new run updates its files. The table has search, a status dropdown, a page size choice and pagination, scrolls vertically with a sticky header, and shows each row collapsed (open it to edit status, reminder, note and files).
- Report: next steps and interview preparation use the full width. Next steps are only what the job needs (apply, requirements to check, honest answers on missing must-haves, a final read of the documents).
- CV: without an AI model the summary is built from your latest title and the skills the job asks for, and unrelated skills are trimmed (at most 14). The AI prompt now asks for a fresh summary, reworded relevant bullets and relevant skills first instead of a copy of the profile. Numbers you add to an achievement are part of the facts the CV may use.
- Font size: choose it in Settings or per application (layout default, 9 to 12 pt). A one-page CV can still shrink to fit.

## 0.4.0 (2026-11-11)

- Review & questions: when an AI model is available, an optional "Suggest answers with AI" button proposes an answer per question. Suggestions use only facts already in your profile, are dropped when they cannot be traced to those facts, and are never saved until you use and submit them.

## 0.3.0 (2026-11-11)

- Importing a CV, pasted text or a description when a profile already exists now asks whether to update the current profile or save a new one (web review page; CLI prompt or `tailrd profile import --new-profile NAME`). The uploaded file is kept only after you confirm, in the profile it was saved to.

- CV page rule: the CV can run to any length. Tick "Keep the CV on one page" (or use `--one-page`) to make Tailrd shrink and trim it; if it still does not fit, the error says to shorten the profile or untick the option.
- Cover letter: tries one page first and uses a second page only when it cannot fit.
- Editable Word files are created by default (`--no-docx` or the options checkbox turns them off).
- Settings: optional link folder for WSL users; each application folder gets a symbolic link there.
- Job drafts: a job that was read is saved and can be resumed from Home or New job, also after leaving for Profile or Settings or restarting.
- Photo crop: sliders that cannot move are disabled and explain why (zoom in to move in that direction).

## 0.2.0 (2026-11-11)

- Several profiles: add, copy, rename, switch and delete; each keeps its own CV data, answers, photo and signature (CLI: `profile list/use/new/remove`).
- Layouts: eight CV layouts and four cover letter layouts, chosen from collapsed pickers with sample pictures. Cover letter layout can be set per application, as a default in Settings, or with `tailrd apply --letter-layout`.
- Photo and signature (JPEG or PNG) can be uploaded straight from the Profile page.
- Messages appear in a tray under the header, fade out and can be closed; failures such as a slow AI model no longer leave the page stuck on "Processing".
- Import: generic "Build my profile" button, AI status that explains a missing Ollama (with install steps in Settings), 90 second AI time limit with a fallback to the built-in reader.
- Responsive pages down to 320 px; Settings in the header, Demo & Guide in the footer, theme choice in Settings.
- Fix: forms with a field named `action` no longer break submission.

## 0.1.1 (2026-11-11)

First release on `main` (the earlier `v0.1.0` tag points to a commit that is not on `main`). Full live demo verified with Gemini; golden text tests no longer depend on line wrapping.

## 0.1.0

First version.

- Profile: import from PDF, DOCX or text (rules plus optional AI with grounding), review and edit, photo (crop, EXIF removal) and signature (upload or draw).
- Jobs: paste text or link (SSRF-guarded), extraction with injection scan, gap questions, duplicate check, DE and EN detection.
- Documents: tailored CV (three layouts, each in German or English) and cover letter (DIN 5008 style and standard English) as tagged PDFs, with fact verification, humanizer, page fitting and upload-ready file names.
- Analysis: ATS score with breakdown, apply recommendation with blockers, interview-chance estimate, next steps and interview prep.
- Interfaces: web UI (profile, new job, options with payload preview, report, applications, settings, light and dark theme) and CLI (`profile`, `job analyse`, `apply`, `demo`, `tracker`, `serve`, `doctor`).
- Providers: Gemini, OpenAI, Anthropic, Ollama; a privacy guard blocks personal data in model requests.
- Extras: editable Word export, two more CV layouts (modern two-column, compact academic), CV comparison between applications, follow-up reminders and CSV export in the tracker, Ollama health check and model picker, optional local OCR for scanned CVs, accessibility scan with axe.
