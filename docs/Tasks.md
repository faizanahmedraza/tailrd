# Tailrd: Tasks

Status legend: `[ ]` not started, `[~]` in progress, `[x]` done. Tick a task only when every acceptance criterion passes. After each task update `Memory.md`.

Format: **ID** Title. Description. *Accept:* acceptance criteria.

## Phase 0: Docs

- [x] **P0-01** Write the six docs (PRD, Architecture, Rules, Design, Tasks, Memory). *Accept:* all six files exist in `docs/`, consistent with each other, summarised to the user for approval before Phase 1.

## Phase 1: Foundation

- [x] **P1-01** Project scaffold. `pyproject.toml`, `src/tailrd/` package, `.venv` instructions, `.gitignore` (data, output, .env, .venv), `.env.example`, folder tree from Architecture.md. *Accept:* `pip install -e .[dev]` works on Python 3.11+; `python -c "import tailrd"` succeeds; git-ignored folders are not tracked.
- [x] **P1-02** Config. pydantic-settings reading `.env` (provider, model, base URL, API key, data dir, output dir, limits). *Accept:* missing key gives a clear message only when an LLM call is attempted; defaults documented; unit test covers env override.
- [x] **P1-03** Errors and logging. `errors.py` taxonomy with `user_message`; redacting logger with rotating file and run ids; ASCII-safe console. *Accept:* redaction test masks email and phone; logging a non-ASCII string does not crash a cp1252 console.
- [x] **P1-04** Core models. Pydantic models for Profile, JobDescription, Gap, ApplicationOptions, CvContent, LetterContent, Analysis, Application. *Accept:* `mypy --strict` clean; round-trip JSON test; `extra="forbid"` enforced.
- [x] **P1-05** LLM interface. `LlmClient` protocol, `FakeLlmClient`, OpenAI-compatible, Anthropic, Gemini, and Ollama adapters (Gemini first, then Ollama), retry with backoff, schema-validated JSON helper. *Accept:* retry test with injected failures (429 then success); schema failure triggers one corrective retry; auth error does not retry.
- [x] **P1-06** FastAPI and CLI skeleton. App factory, 127.0.0.1 binding, Origin and session-token middleware, `/health`, Typer CLI with `serve` and `doctor`. *Accept:* `tailrd serve` shows a page; mutating request without token returns 403; `tailrd doctor` reports Python, renderer, fonts, LLM config.
- [x] **P1-07** Fonts bundle. Add Source Sans 3 and Inter (OFL) with licence files; font registry. *Accept:* registry resolves files; licence present; glyph check confirms ä ö ü Ä Ö Ü ß € present.
- [x] **P1-08** Quality tooling. ruff, mypy strict, pytest, pre-commit, optional `make check` or a `scripts/check.ps1`. *Accept:* one command runs lint, types, tests green on the empty skeleton.

## Phase 2: Profile store

- [x] **P2-01** Text extraction. PDF (pdfplumber, pypdf fallback), DOCX (python-docx), TXT, pasted text. *Accept:* sample files in each format extract text; scanned or encrypted PDF raises `UnparseableDocumentError` with the paste-text hint; size and type limits enforced.
- [x] **P2-02** Profile parser. LLM extraction into `Profile` with a rule-based fallback for contact details and section splitting; stable item ids. *Accept:* fixture CVs (DE and EN) parse with at least 90% field accuracy (test counts); no invented fields (fields not in the text are null); unit tests with `FakeLlmClient`.
- [x] **P2-03** Profile store. Atomic JSON write to `data/profile/profile.json`, raw upload to `data/profile/source/`, schema version and migration hook. *Accept:* human-readable indented UTF-8 file; crash during write leaves the old file intact (test); source file kept with original name sanitised.
- [x] **P2-04** Diff and confirm. Structural diff between old and new profile; confirmation required before overwrite. *Accept:* diff lists added, removed, changed fields; overwrite without confirmation is rejected by the service; unit tests for nested lists.
- [x] **P2-05** CLI profile commands. `profile import`, `show`, `set <path> <value>`, `add`, `delete <path>`, `wipe`. *Accept:* each command works on the sample profile; destructive ones prompt; `wipe` removes profile, answers, source, and assets after confirmation.
- [x] **P2-06** UI profile page. View, edit, add, delete per field and per list item; wipe in the danger zone; first-run import flow with review screen. *Accept:* edits persist and show a diff and confirm; validation errors appear next to the field; keyboard operable.
- [x] **P2-07** Answers log. `data/profile/answers.json`, API to record answers, skipped items as known gaps, optional merge into the profile with consent. *Accept:* a saved answer is reused for the next JD without asking; skipped gap is remembered; unit tests for lookup by question key.
- [x] **P2-08** Extras and personal fields. Work authorization, location, notice period, salary expectation, address, preferences (language, layout, default place), and optional birth data, nationality, marital status. *Accept:* all editable; personal fields flagged excluded-from-CV by default; unit test that they are absent from generated CV content unless opted in.

## Phase 3: JD analysis

- [x] **P3-01** URL fetcher. Guarded fetch with HTML to text. *Accept:* rejects non-http(s), loopback, private, link-local after DNS resolution and on redirects; enforces size and time limits; table-driven security tests pass; failure offers paste text.
- [x] **P3-02** JD extractor. LLM extraction into `JobDescription`: company, title, job ID, location, seniority, must-have and nice-to-have, keywords, responsibilities, contact person, language, "no photo" hint. *Accept:* fixture DE and EN JDs produce expected fields; missing company or title raises `JdIncompleteError` and the UI asks; JD injection fixture is flagged.
- [x] **P3-03** Language detection. `lang.detect` DE/EN with confidence. *Accept:* at least 95% on a small labelled fixture set; mixed text returns lower confidence; user override wins.
- [x] **P3-04** Job ID and slug. Use the JD ID if present else a short deterministic slug (for example `ref-` plus 6 chars of a hash of company and title). *Accept:* same JD gives same slug; slug is filesystem-safe; `job_id_generated` is set.
- [x] **P3-05** Gap detector. Deterministic comparison of requirements vs profile (tools, certs, language level, work permit, years, metrics) with synonym matching, producing missing or ambiguous items. *Accept:* seeded cases detect each gap kind; already-answered or skipped items are not asked again; no gap questions for facts present in the profile.
- [x] **P3-06** Question batch. Short specific questions in one batch (LLM only for wording, with deterministic fallbacks), answer, skip, and "save to profile" consent; personal-data prompts separate. *Accept:* one batch per application; skip recorded as known gap; nothing saved without consent; CLI and UI both work.
- [x] **P3-07** Duplicate-JD check. Normalised hash of JD text plus company and title match against the tracker. *Accept:* repeat JD shows a warning with the earlier run; user can continue or open the previous run.

## Phase 4: Generation and PDF

- [x] **P4-01** Language module core. Labels, date formatters, closings, subject lines, salutations for DE and EN. *Accept:* table-driven tests per language (periods, full dates, long dates, "heute"/"Present"); a formatter for one language cannot emit the other language's pattern.
- [x] **P4-02** LLM payload builder. Allow-list payload plus preview text. *Accept:* tests assert photo, signature, birth data, marital status, nationality, email, phone, street never appear; preview equals what is sent byte for byte.
- [x] **P4-03** CV writer. Rewrites and reorders per JD with the fact ledger and `source_ids`; relevance ordering; page target (1, or 2 for senior). *Accept:* output validates as `CvContent`; every item has `source_ids` that exist; ordering puts most relevant experience first in tests with `FakeLlmClient`.
- [x] **P4-04** Fact verifier. Numbers, dates, entities, tools, degrees checked against profile and answers. *Accept:* seeded fabrications (invented metric, tool, employer, degree) are all caught; legitimate rewording passes; repair loop of at most 2 retries then `VerificationError` listing claims.
- [x] **P4-05** Cover letter writer. 250-350 words, hook, two evidence paragraphs, confident close, real company and role; prose only. *Accept:* constraints validated by code (word count, no bullets, company and role named); letter claims pass the verifier.
- [x] **P4-06** Humanizer. Banned-phrase lists (DE and EN), structure checks, targeted rewrite pass, change log. *Accept:* every seeded cliché is flagged and rewritten; final text has zero banned hits or the remaining ones are listed in the report; em-dash count at most 2; rewrite re-passes the verifier.
- [x] **P4-07** Template engine. Discover `src/templates/`, validate manifests, Jinja2 environment with autoescape, fixed context. *Accept:* dropping a new valid folder makes it appear in the registry and CLI list without code changes (test); invalid manifest gives a clear error.
- [x] **P4-08** PDF renderer. Chromium via Playwright behind `PdfRenderer`; A4; embedded fonts; post-checks (fonts embedded, text extractable, image count). *Accept:* renders a minimal template; `tailrd doctor` explains how to install the browser; post-checks fail the run with `RenderError` when violated.
- [x] **P4-09** Fit loop. Page-count check, drop lowest-relevance items, then font reduction to the manifest minimum. *Accept:* long fixture profile fits the page target; items dropped are reported; font never below manifest min; `LayoutFitError` otherwise.
- [x] **P4-10** Output naming and writer. Sanitise, archive path, upload-ready copies, `_DE`/`_EN` suffixes, atomic writes, idempotency, `analysis.md`, `jd.txt`. *Accept:* path-property tests (no escape, no reserved names); same run id rewrites identical paths; root copies overwritten; both-language run produces suffixes in both locations.
- [x] **P4-11** Pipeline orchestration. `pipeline.py` wiring intake to output, run ids, progress events. *Accept:* end-to-end test with `FakeLlmClient` produces both PDFs and analysis for one JD; progress events emitted in order.

## Phase 5: Layouts, language, photo and signature

- [x] **P5-01** Layout "Lebenslauf (DE)". Template per Design.md section 11. *Accept:* golden test passes (text and metrics); photo box 35 x 45 mm top right; sections in order; place, date, signature at the end; umlauts render.
- [x] **P5-02** Layout "International (EN)". Template per section 12. *Accept:* golden test passes; photo off by default; one column; date format `Mon YYYY` only.
- [x] **P5-03** Layout "ATS-Safe". Template per section 13. *Accept:* zero images in PDF; no tables or columns; reading order equals visual order; text extractable.
- [x] **P5-04** Cover letter layouts. `din5008_de` and `standard_en` per section 14. *Accept:* golden tests; one page for 350-word letters; subject lines match the brief exactly; salutation, closing, and optional Anlagen line correct.
- [x] **P5-05** Photo handling. Upload, validation, EXIF strip, 3:4 crop tool, size limit, compression, stored at `data/profile/assets/photo.<ext>`. *Accept:* oversize or wrong-type files rejected clearly; stored crop is 3:4; embedded at about 35 x 45 mm; compressed under the size cap; UI note about photos in Germany shown; per-application toggle with layout defaults.
- [x] **P5-06** Signature handling. Upload transparent PNG or draw in UI; auto background removal and trim; stored at `data/profile/assets/signature.png`; per-document toggle; off in ATS-Safe. *Accept:* drawn and uploaded signatures end up trimmed with alpha; appears at the end of the DE CV and under the closing of the letter with typed name; never present in LLM payloads (test).
- [x] **P5-07** Place and date line. Default today and profile city, both overridable, per-language format. *Accept:* "München, 07.11.2026" and "Munich, 7 November 2026" produced from the same inputs; override works; shown at the end of the DE CV above the signature and top right of the letter.
- [x] **P5-08** Language selection and both-languages run. Auto-propose, override DE, EN, or both; headings, dates, letter, closing all follow. *Accept:* both runs produce `_DE` and `_EN` files in both locations; no mixed-language headings or dates in any document (test scanning for the other language's labels and date patterns).
- [x] **P5-09** Personal-data consent flow. Ask before including birth date, marital status, nationality (and birth place) in a CV. *Accept:* default excluded; per-application opt-in with explanation; chosen fields rendered in Persönliche Daten only in layouts that allow them.
- [x] **P5-10** Umlaut and font checks in the renderer. *Accept:* post-check verifies embedded fonts and extracted text containing ä ö ü Ä Ö Ü ß matches the source.

## Phase 6: Scoring and advice

- [x] **P6-01** ATS scorer. Keyword match (weighted, synonyms), section structure, formatting, seniority and experience fit, with matched and missing keywords. *Accept:* unit tests per component with fixtures; weights sum to 100; the breakdown adds up to the total; deterministic.
- [x] **P6-02** Apply recommendation. Strong Yes / Yes / Maybe / No with 3-5 reasons, using hard blockers (permit, mandatory language, mandatory certification). *Accept:* boundary tests for thresholds; reasons reference real factors; blockers force No or Maybe.
- [x] **P6-03** Interview-chance estimate. Low / Medium / High with a % range and explanation, labelled as an estimate. *Accept:* range width at least 10 points; the report states it is an estimate; monotonic with the score in tests.
- [x] **P6-04** Next-steps checklist. Apply by a date, contact a recruiter, update LinkedIn, prepare a portfolio piece, tailored to gaps. *Accept:* 4-6 items; dates computed from the injected clock; recruiter item uses the contact person if known.
- [x] **P6-05** Interview prep. Technical topics, likely behavioural questions mapped to the user's experience (STAR hooks from real profile items), company research points, questions to ask, gaps to address honestly. *Accept:* every STAR hook references an existing profile item id; gaps section lists only real gaps; short bullets only.
- [x] **P6-06** Report rendering. `analysis.md` writer and the UI report view. *Accept:* markdown contains all sections and the estimate disclaimer; UI shows the same data; humanizer change log and unresolved flags included.

## Phase 7: UI polish

- [x] **P7-01** Design tokens and theme. Tailwind build with the tokens, light and dark, vendored fonts and JS. *Accept:* theme toggle persists; no external network requests at runtime (checked in browser).
- [x] **P7-02** Wizard flow. JD, review, questions, options, payload preview, generate, report. *Accept:* completing a run through the UI with `FakeLlmClient` works; back navigation keeps entered data; layout, language, photo, signature, place and date controls present.
- [x] **P7-03** States. Empty, loading, error, verification stop, fit error per Design.md section 9. *Accept:* each state reachable and covered by a UI test or screenshot check.
- [x] **P7-04** Accessibility audit. axe on every page in both themes, contrast script for all token pairs, keyboard pass. *Accept:* no serious or critical axe findings; all text pairs at least 4.5:1; measured values recorded in Design.md.
- [x] **P7-05** Privacy notice and payload preview. Provider badge (local or remote), "what is sent", never-sent list. *Accept:* preview shown before the first send per application; matches the payload exactly.
- [x] **P7-06** Application tracker. SQLite table, status, dates, notes, list and edit UI, CLI `tracker list`. *Accept:* each run creates a draft entry; status changes persist; filter by status works.
- [x] **P7-07** Settings page. Provider, model, key status, defaults, theme. *Accept:* keys never displayed; changes persist to `.env` or settings file with confirmation.

## Phase 8: Testing and release

- [x] **P8-01** Unit test suite complete. Parser, JD extractor, naming and paths, ATS scorer, date formats per language, humanizer, verifier, gaps, payload. *Accept:* coverage at least 85% on `src/tailrd` (excluding live adapters).
- [x] **P8-02** Snapshot tests. Each CV layout in DE and EN, letters in DE and EN. *Accept:* goldens committed; `--update-golden` workflow documented.
- [x] **P8-03** Umlaut rendering test. *Accept:* extracted text equals source with all umlauts and ß; fonts embedded.
- [x] **P8-04** Text extractability with photo and signature on. *Accept:* full text and logical order extracted from DE CV and letter with both images present.
- [x] **P8-05** ATS-Safe no-images test. *Accept:* zero images and zero image XObjects.
- [x] **P8-06** Integration and privacy tests. End-to-end with `FakeLlmClient`; payload privacy assertions across the whole pipeline. *Accept:* green; no sensitive field in any recorded request.
- [x] **P8-07** README and samples. Setup and run commands for Windows (PowerShell) and Unix, `samples/profile.sample.json` (synthetic), `samples/jd_de.txt`, `samples/jd_en.txt`. *Accept:* a fresh clone follows the README to a running app and a demo run.
- [x] **P8-08** Demo run. Sample JD in, both PDF sets out (DE and EN), report shown. *Accept:* files exist in both locations with correct names; report displayed; no fabricated facts (verifier green).
- [x] **P8-09** Release checklist. `pip-audit`, licence check for fonts and deps, CHANGELOG, tag `v0.1.0`. *Accept:* checklist in Memory.md fully ticked.

## Backlog: additional features (post-MVP)

- [x] **B-01** DOCX export of CV and letter. *Accept:* opens in Word, headings preserved, DE/EN dates intact.
- [x] **B-02** Version diff between two generated CVs for the same company or across jobs. *Accept:* text diff view highlights changes.
- [x] **B-03** More templates (examples: two-column modern, compact academic). *Accept:* added as folders only, no Python changes.
- [x] **B-04** Offline mode polish with Ollama (model picker, health check, payload stays local). *Accept:* full run with no internet.
- [x] **B-05** Tracker extras: reminders, export CSV. *Accept:* CSV export validated.
- [x] **B-06** Optional OCR for scanned CVs. *Accept:* clear opt-in and local only.
- [x] **B-07** Optional remote-AI job search. Activates only when a remote AI provider (Gemini, OpenAI, Anthropic) is configured, ready, and enabled in Settings. Saves named search preferences only (no listings stored), combines provider web search with keyless public job boards (Arbeitnow, Remotive, Himalayas, Bundesagentur Jobsuche), verifies every link in plain code, reports plan/credit limits cleanly, and opens matches in Step 2 (Review & questions). *Accept:* gating, preference persistence, provider web search adapters, plain-code verification, plan-limit handling, and UI/CLI routes covered by tests.

## Phases 9 to 13: AI integrations (MCP, RAG, LangGraph, CrewAI)

Design: `Architecture.md` section 15. Decisions: `Memory.md`. Each integration is an optional pip extra; without it Tailrd behaves as before. Invariants kept in every phase: one privacy boundary (`GuardedLlmClient`), nothing invented (verifier), deterministic scores, local-first, visible payload.

**Phase 9: Shared groundwork**
- [x] **P9-01** Optional extras `mcp`, `rag`, `graph`, `crew` in `pyproject.toml`; `tailrd.extras.require()`; `doctor` lists them. *Accept:* base install imports no extra (checked in a fresh interpreter); a missing extra is reported with its install command and never fails `doctor`.
- [x] **P9-02** Privacy test tools: `no_network` fixture (loopback only, DNS blocked, also records attempts a library swallowed), `LeakRecorder`, `assert_no_personal_data` in `tests/privacy_guard.py`. *Accept:* deliberate leaks in `test_privacy_harness.py` fail.
- [x] **P9-03** Banned-API lint (ruff `TID251`) for framework model clients and provider SDKs. *Accept:* `ruff check` fails on an import of a banned module (tested).
- [x] **P9-04** Docs: Architecture, Rules, Memory updated. *Accept:* docs agree with each other.

**Phase 10: MCP server (stdio only)**
- [x] **P10-01** Server (`tailrd.mcp_server`, MCP SDK 2.x `MCPServer`) and `tailrd mcp`. *Accept:* tools listed over a real stdio connection; stdout carries only protocol messages.
- [x] **P10-02** Tools over the existing services: `profile_summary`, `list_profiles`, `use_profile`, `analyse_job`, `complete_job`, `answer_gaps`, `preview_payload`, `generate_application`, `fit_report`, `tracker_list`, `tracker_due`, `tracker_set_status`, `list_layouts`, `search_jobs`; resources `tailrd://layouts`, `tailrd://applications/{id}/report`; prompt `tailor_for_job`. *Accept:* each tool tested through the SDK's in-memory client with `FakeLlmClient`.
- [x] **P10-03** `guard_output()` on every tool result. *Accept:* privacy scan of every tool result finds nothing.
- [x] **P10-04** Elicitation consent for saving answers to the profile. *Accept:* without elicitation support or with a decline, nothing is saved to the profile.
- [x] **P10-05** README section "Use Tailrd from an MCP client" (Claude Desktop, Claude Code, Windows with WSL). *Accept:* a fresh setup works by following it.

**Phase 11: Local RAG (keyword always, plus Ollama embeddings when available)**
- [x] **P11-01** Corpus (facts, answers, past jobs) and BM25 index per profile in `index.db`. *Accept:* incremental by content hash; profile wipe removes the index.
- [x] **P11-02** Ollama embedder (`bge-m3`), used automatically when available; loopback only. *Accept:* with Ollama stopped or the model missing, results equal keyword-only results and no error is shown; `doctor` gives the pull command; `sqlite-vec` has a Windows wheel.
- [x] **P11-03** Retrieval evaluation set and `tailrd rag eval`. *Accept:* recall at least 0.9 for must-have entries.
- [x] **P11-04** `select_evidence` in the CV and letter writers. *Accept:* preview equals what is sent; ATS score unchanged; the verifier checks against the full profile; omitted facts listed in the report.
- [x] **P11-05** Answer reuse in gap questions (web, CLI, MCP). *Accept:* offered, never applied without a click.
- [x] **P11-06** Similar past applications on the review and report pages. *Accept:* scores identical with and without RAG.

**Phase 12: LangGraph orchestration**
- [x] **P12-01** State and runtime context. *Accept:* the job-flow state round-trips through the checkpointer; no bytes or clients in a checkpoint (the run graph is never checkpointed).
- [x] **P12-02** Run graph over the same step functions as the classic loop. *Accept:* same documents and scores under both engines.
- [x] **P12-03** Job flow with `interrupt()` for gap questions and options, checkpointed in `data/graph.db`. *Accept:* resumes from a new process. Used by MCP; web and CLI keep their question pages.
- [x] **P12-04** CV repair loop as graph edges. *Accept:* repair limit 2 and `VerificationError` unchanged. The fit loop stays inside a node (it needs the PDF bytes).
- [x] **P12-05** Default engine `auto` (LangGraph when installed). *Accept:* existing drafts resume without migration (the flow starts from the draft record).

**Phase 13: Review panel (CrewAI, optional)**
- [x] **P13-00** Install conflict settled: CrewAI needs `mcp<2` and `pydantic<2.13`, so `[crew]` is installed in a separate environment; the panel is engine-agnostic and has a built-in engine with the same prompts, so it works without CrewAI. *Accept:* decision in `Memory.md`; `doctor` and the README say so.
- [x] **P13-01** `TailrdCrewLLM` adapter over `GuardedLlmClient`; telemetry, tracing and tracking off; CrewAI's task-output store cleared after every run. *Accept:* crew run passes with sockets blocked and no swallowed network attempt.
- [x] **P13-02** Three critics (recruiter, hiring manager, ATS reviewer) and `ReviewNote`. *Accept:* scores identical with and without the panel, on both run engines and with CrewAI.
- [x] **P13-03** Report, web, CLI and MCP output "Second opinions (AI, not scored)"; proposed wording goes through the verifier. *Accept:* wording with unsupported facts is withheld with the verifier's reason.
- [x] **P13-04** `doctor` check. *Accept:* clear message when CrewAI cannot be installed on the user's Python (supports 3.10 to 3.13).

**Agent automation (multi-agent setup)**
- [x] **P14-01** `AGENTS.md` + thin adapters, on-demand `tailor-application` skill, policy file with local override, PreToolUse/PostToolUse hooks for Antigravity, Claude Code and Cursor, privacy ignore files. *Accept:* `tests/unit/test_agent_hooks.py`.
- [x] **P14-02** `profile summary`, `profile portal-fields`, `profile docs`, `tracker stage-files`, `TAILRD_EXTRA_DOCS_DIR`. *Accept:* `tests/unit/test_portal_documents.py`.
- [x] **P14-03** `tracker check` / MCP `tracker_check_companies` to skip employers already applied to. *Accept:* `tests/unit/test_tracker_lookup.py`, MCP flow test.
- [x] **P14-04** Codex hooks (`.codex/hooks.json`: PreToolUse deny, PermissionRequest auto-approve for the allowlist, `apply_patch` post-edit checks) and `.codex/config.toml` (Tailrd + Playwright MCP, live web search); Cursor/Antigravity hook paths resolve from the project root, Cursor snake_case replies, Antigravity `auto_approve`; Playwright MCP in every project MCP config. *Accept:* `tests/unit/test_agent_hooks.py`.
- [x] **P14-05** Unfinished applications first: on every apply request the agent finishes tracker `draft` entries and jobs read but never turned into documents (MCP `open_jobs`, `tailrd job open`, `tailrd apply --draft <id>` reusing the saved posting and the answers given for that job) before starting new ones; for a pasted job it finds the form from the posting text or a web search for company + role. *Accept:* `tests/integration/test_cli_apply.py`, `tests/integration/test_mcp_server.py`.
- [x] **P14-06** Humanizer covers the signs of AI writing from en.wikipedia `Wikipedia:Signs_of_AI_writing` (and its talk page) and de.wikipedia `Wikipedia:Anzeichen_für_KI-generierte_Inhalte` in `banned_en.yaml` / `banned_de.yaml`; writer prompts tell the model to avoid them. *Accept:* `tests/unit/test_letter_humanizer.py`.
- [x] **P14-07** Tracker details and `status_history`, reply numbers, answers as sent, letter-only rewrite, `needs_edit` letters, profile check, portal-only profile fields and standing rules in the policy. *Accept:* `tests/unit/test_tracker_history.py`, `tests/unit/test_profile_check.py`, `tests/unit/test_scoring.py`, `tests/integration/test_pipeline.py`, `tests/unit/test_agent_hooks.py`.
- [x] **P14-08** Quick go/no-go before AI use (`jd/check.py`), email drafts (`generate/email_writer.py`), interview chance from tracker results with the old number renamed to keyword match. *Accept:* `tests/unit/test_job_check.py`, `tests/unit/test_email_writer.py`, `tests/unit/test_tracker_history.py`, `tests/integration/test_answers_web.py`.
- [x] **P14-10** The connected agent can write the text over MCP, without an API key (`llm/agent.py`, `use_writer`, `writing_task`, `submit_text`, `TAILRD_MCP_WRITER`). *Accept:* `tests/integration/test_mcp_agent_writer.py`.
- [x] **P14-11** Switching profiles asks for a complete switch (own applications, unfinished jobs, search preferences, job folders) or the profile only, in the web UI, CLI and MCP. *Accept:* `tests/unit/test_profiles.py`.
- [x] **P14-12** Own Gmail account and upload folder per profile after a complete switch; agent sessions fixed to one profile with `TAILRD_PROFILE`, each with its own browser logins. *Accept:* `tests/unit/test_fixed_profile.py`.
- [x] **P14-13** Header profile switch in a dialog, search pickers in "Compare two CVs", short-lived Ollama status for pages and long-lived caching of versioned static files. *Accept:* `tests/unit/test_profiles.py`, `tests/unit/test_tracker_extras.py`.
- [x] **P14-09** Full backup and restore in Settings and the CLI (`backup.py`): checked completely before anything changes, previous data saved first, no secrets in the file. *Accept:* `tests/integration/test_backup.py`.

**Follow-ups (backlog)**
- [ ] **P-F1** Web and CLI question pages on the LangGraph job flow (today only MCP uses its interrupts). *Accept:* a job stopped at the questions resumes in any front-end.
- [ ] **P-F2** Install `[crew]` and `[mcp]` together once CrewAI supports `mcp` 2 and current pydantic. *Accept:* `pip install -e ".[mcp,crew]"` resolves; the CI job runs the CrewAI tests.
- [ ] **P-F3** Apply a reviewer's proposed wording with one click (through the verifier and, for letters, the humanizer). *Accept:* an applied line with an unsupported fact is refused.
- [ ] **P-F4** Index the final CV and letter content of each run (`content.json`) for RAG. *Accept:* similar applications can show what was sent.
- [ ] **P-F5** MCP over local HTTP (127.0.0.1 with the session token) when a client needs it.

