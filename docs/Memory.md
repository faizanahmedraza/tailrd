# Tailrd: Memory

Update after every work session. Newest entries on top within each section.

## Current status

- Date: 2026-11-11
- Phase: all phases and the backlog are done and merged with the UI work from `a98af27`. Live demo passed with Gemini on 2026-11-11 (see Completed tasks).
- Code: everything above plus Word export, two more layouts, CV diff, reminders and CSV, Ollama health and offline run, optional OCR, axe scan. `scripts/check.ps1` green: ruff, format, mypy strict, about 390 tests including golden PDFs.

## Completed tasks

- 2026-11-16: UI pass 2. Guided tour in `static/tour.js` (steps list at the top; targets are `data-tour` attributes; state in `sessionStorage` key `tailrd-tour`, so it can move between pages; a page that is not the expected step ends it). Confirm dialog replaces `window.confirm` (`confirmDialog` in `app.js`; button label from `data-confirm-label` or the button text). `Section.item_label` in `api/profile_view.py` marks list-like sections, which `profile.html` renders as `.compact-table`. `_dropzone.html` macro wraps file inputs. `.sticky-actions` on long forms; the busy banner is placed above that bar and scrolled into view. Browser tests: `profile_url` fixture in `tests/integration/test_a11y.py` serves a filled profile (axe in both themes, 320 px fit), plus tour and confirm-dialog tests. Lesson: never fade text in (opacity) on load; axe measures mid-animation and reports contrast failures.

- 2026-11-16: UI redesign, Swiss Editorial (branch `feat/ui-swiss-editorial`). `app.css` rewritten with the same class names, so templates and `app.js` hooks are unchanged; `.card` is now a ruled section, not a box. Fonts: IBM Plex Sans, Serif and Mono woff2 in `src/assets/fonts/ui` (licence `OFL-IBMPlex.txt`); Inter removed. Real progress: `JobSession.progress` collects `run_application(on_progress=...)` and `GET /jobs/<sid>/progress` returns it; `app.js` polls it once a second for `/generate` and `/report/skill`. `llm_for` now returns no client when `ai_status` says Ollama is not usable (also when the model is missing). Mobile tables use `data-label` on cells. Test wording updated where copy changed on purpose ("1 question about this job", "No applications yet", "No profile yet, so nothing to compare"). Also fixed two lint errors in `scripts/probe_import.py` that kept `check.sh` from passing.

- 2026-11-12: Word files follow the layout. `render/docx_export.py` holds one `CvStyle` per CV layout (and `LetterStyle` per letter layout) with colours, head kind (left, centred, banner, side column), entry kind (inline, grid, plain) and section order; `render/docx_kit.py` has the primitives (tables, borders, pictures, exact line heights, DIN fold marks as VML lines in the header, font embedding). Embedded fonts are subset copies renamed to the family (the bundled Source Sans 3 files carry the name ExtraLight inside, which Word would not match). Checked by converting with Word (COM) and comparing with the PDF. Word adds paragraph spacing where CSS merges margins, so the last entry's gap is reduced by the heading gap. Table row heights exclude cell padding. ATS formatting score is full for any clean file (`Layout tip` note only); structure checks are case-insensitive. `fill_page` (fitter) adds section gap, line spacing and font in turns while the page count stays; `gap_extra` reaches the layouts through `engine.render_html`. Language names via `lang/names.language_label`. Beware: reading a source file with PowerShell 5.1 `Get-Content` without `-Encoding UTF8` and writing it back corrupts non-ASCII characters.

- 2026-11-12: Applications table actions. `_app_actions.html` macro (Continue for drafts, View, Delete with `data-confirm`) is shared by Applications and Home; `GET /tracker/<id>` detail page, `POST /tracker/<id>/delete` (`TrackerRepo.delete`; files stay), Home shows the flash. The `#` column is a running row number (`first_number + loop.index0`), not the id. Sorting: `sort` (`added`, `company`, `role`, `status`, `applied`, `follow_up`) and `dir` query parameters, header links built in `tracker_page` (`headers`), empty dates last.

- 2026-11-12: Accuracy and layout pass. `skills.similar_hit` (word families in `RELATED_GROUPS`, stems, near spellings) feeds ATS scoring (`AtsInputs.answers`, `AtsReport.covered`: profile and answer evidence counts as matched) and project ranking; `MAX_PROJECTS=3` in tailored mode; `include_certifications` option (`--no-certifications`). Photo and signature are language-independent (ATS-Safe stays image-free; separate `include_signature` for the CV and `letter_signature`). Letters use flow layout between the address block and subject. `output/mirror.py` copies the whole output folder to `TAILRD_LINK_DIR` as real files. Applications: `POST /tracker/<id>/resume` reopens a draft application's job; Home shows the latest three.

- 2026-11-12: CV content mode (`ApplicationOptions.cv_mode`, `TAILRD_CV_MODE`, Settings radio, options radio, `--cv-mode`): `strict` makes `write_cv(strict=True)` skip the model and copy the profile (own summary, all bullets, all skills, all projects). Orphan control: `fit_pages(render_spaced=, spacing=)` alternates one font step and one line-spacing step (down to 1.1) before dropping content; `PdfReport.last_page_lines` and `SPILL_LINES` (8) let the pipeline retry a multi-page CV whose last page is only a spill.
- 2026-11-12: Big UX pass. Profile cards edit as a whole (`api/profile_forms.py` field specs per card kind, `GET/POST /profile/edit-card`, `profile/edit.update_item`); selects come from `profile/choices.py`; `Extras.eu_work_permit` and `Extras.relocation` added (both in the fact ledger, EU permit counts as work authorization for gaps and blockers). Bullet metrics are part of the ledger via `Bullet.full_text`. Questions: `suggest_answers` returns up to three grounded options per key, shown as radios (`data-option`) next to a free text answer. Drafts: `DraftStore.find_same` (text hash, link, or company plus real reference) so the same job continues its draft; stepper macro `_stepper.html` with `reached_step(session)`. Tracker: `TrackerRepo.find_existing` (hash or company plus real job id) makes a run update the entry (status and notes kept, `RunResult.application_updated`); `/tracker` has `q`, `status`, `page`, `per_page`, collapsed detail rows (`data-row-toggle`). Next steps shortened (`scoring/nextsteps.py`). CV: no-AI summary from latest title and matched skills (`_tailored_summary`), skills capped at 14, prompt `cv_write` v2. Font size: `ApplicationOptions.font_size_pt`, `TAILRD_DOC_FONT_SIZE`, `pipeline.font_range`. Goldens regenerated because the no-AI summary changed.

- 2026-11-11: Questions UI. `POST /jobs/<id>/suggest` now returns JSON (`suggestions` by key, `asked`) or `{error}`; `app.js` fills `[data-answer]` fields in place (only empty ones or ones still marked `data-ai`) and toasts success, warning or error. Questions are `<details class="card question">`, collapsed, with textareas (number kind: `type=number`) and a status badge.
- 2026-11-11: Optional AI suggestions for gap questions (`gaps/suggest.py`, prompt `answer_suggest.md`, `POST /jobs/<id>/suggest`). The button shows only when `llm_for` returns a client and there are questions. Output is grounded: a suggestion needs known ledger `source_ids`, numbers must appear in the cited facts, number questions take a bare number; everything else is dropped. Requests go through `GuardedLlmClient` and contain only the ledger and the questions. Suggestions live in the session only; nothing is recorded until the user submits answers.

- 2026-11-11: Import target choice. When a profile exists, the import review page asks "Update my current profile" or "Save as a new profile" (name field); the CLI asks the same, or use `--new-profile NAME`. The raw upload is no longer written before confirmation (`keep_source=False` in `ProfileService.parse_*`, saved to the chosen profile on confirm). Released as 0.3.0 together with the page rules, drafts and link folder below.

- 2026-11-11: Page rules, drafts and links. The CV may run to any number of pages unless "Keep the CV on one page" is ticked on the options page (`ApplicationOptions.cv_one_page`, `tailrd apply --one-page`); then the font shrinks, least relevant items are dropped, and if it still does not fit a `LayoutFitError` tells the user to shorten the profile or untick the option. The cover letter always tries one page (smaller font first) and falls back to a second page at the normal size with a warning (`fit_pages(allow_overflow=True)`). Word files are on by default (`export_docx=True`, `--docx/--no-docx`). Settings has an optional link folder (`TAILRD_LINK_DIR`, for example a Windows folder when running in WSL): every run folder gets a symbolic link there (`output/links.py`; failures only warn). Superseded on 2026-11-12: `output/mirror.py` copies the whole output folder as real files. Jobs are saved as drafts in `data/drafts/<id>.json` after reading, completing and answering (`jd/drafts.py`); Home and New job list open drafts with Resume and Discard, and a draft survives restarts and visits to Profile or Settings. Gap questions are recomputed on every visit and skip questions already answered for the job. Photo crop: sliders that cannot move (photo is wide, tall or exactly 3:4) are disabled with an explanation; zoom in to move in that direction.

- 2026-11-11: Cover letter layout choice: four letter layouts (`din5008_de`, `standard_en`, new `modern_letter` and `minimal_letter`), `ApplicationOptions.letter_layout` (falls back to the language standard when a layout does not support the letter language), default in Settings (`TAILRD_DEFAULT_LETTER_LAYOUT`), `--letter-layout` in `tailrd apply`, previews at `/layouts/letter/<id>/preview.png`. Layout pickers are collapsed by default and the summary names the current choice (images load only when opened).

- 2026-11-11: Several profiles (`profile/registry.py`, `data/profiles.json`; the first profile keeps `data/profile` so nothing migrates; `Settings.profile_dir` follows the active one; UI card under Profile and CLI `profile list/use/new/remove`). Layout cards have no radio dot (whole card is the control, the selected one is highlighted); Settings has no Auto card, a short hint and a Clear choice button. Three new layouts as folders only: `executive_banner`, `dark_sidebar`, `minimal_centered`. Settings moved to the header, Demo & Guide to the footer, footer made smaller.

- 2026-11-11: Responsive and navigation pass. Layouts are chosen from picture cards (sample CV rendered from made-up data by `render/preview.py`, served at `/layouts/<id>/preview.png?lang=`, cached under `data/cache/layout-previews`; each manifest has a `description`). The Profile page always shows a Photo and signature card with direct JPEG/PNG/WebP upload. Theme picker moved from the header to Settings; the footer links only to Settings. CSS now avoids sideways scrolling at 320 px (browser test at 320, 375 and 768 px).

- 2026-11-11: Import UX fixes. Import and job-analyse routes are plain `def` (threadpool) so a slow model cannot freeze the server; `parse_profile` gives the AI 90 s, then falls back to rules with a warning. The form button is generic ("Build my profile" / "Update my profile"); the AI box shows `ai_status()` (Ollama missing, stopped, model missing, no key) and disables the checkbox when unusable. All transient messages (`data-toast` in templates) move to a tray under the header: bullets when several, small font, close button, fade after 7 s (info), 10 s (warning), 12 s (error), paused on hover or focus. The submit script shows JSON or 5xx replies as an error toast instead of blanking the page, and stops waiting after 5 minutes. The rule reader no longer turns a free-text paragraph into the name. Settings explains what Ollama is and how to install it.
- 2026-11-11: Full live demo (`tailrd demo`, Gemini, both languages): all four PDFs written, no unsupported claims (verifier green), DE letter 1 page, report shown (ATS 80 DE and 76 EN, Maybe because of the work-permit blocker). Gemini returned some 503s that the retry handled. Golden text comparison now ignores line wrapping (`flow()` in `test_golden_pdfs.py`) because another machine rendered different wraps; goldens regenerated from the merged code.
- 2026-11-10: UI/UX design system & interactive polish (Phase 7 + Backlog UI). Vendored `Inter-Variable.ttf` served from `/fonts/`, sticky header with active nav state, provider privacy badge and quick theme switcher (`Auto`/`Light`/`Dark`), wizard stepper across all job steps, dashboard overview cards on Home with one-click sample profile & sample JD loaders, interactive layout hints & payload copy on Options, ATS score ring gauge + visual breakdown bars + interactive tabbed PDF preview & checklist on Report, quick profile search/jump pills, keyboard-accessible photo crop (`Arrow` keys and `+`/`-`) and signature pad `Undo stroke`, tracker status filter pills with archived file links and interactive diff filter (`Show all lines` / `Changes only`), and Environment & Capabilities status card on Settings.
- 2026-11-10: Backlog B-01 to B-06 and P7-03, P7-04. B-01 Word export (`render/docx_export.py`, `--docx`, options checkbox; no images). B-02 `tracker diff` and `/tracker/compare` (text of the archived CV PDFs). B-03 layouts `modern_two_column` and `academic_compact` (folders only; goldens added). B-04 Ollama `list_models`, doctor check, settings model picker, remote Ollama counts as remote, offline pipeline test with sockets blocked. B-05 follow-up date (auto +7 days when applied), `tracker due`, CSV export with formula protection. B-06 `profile/ocr.py` (Tesseract, opt-in, local, 6 pages max). P7-04 axe scan test and measured contrast in Design.md.
- 2026-11-10: P5-07, P5-09, P6-01 to P6-06, P7-01, P7-02, P7-05, P7-06, P7-07, P8-07, P8-08. P7-01 note: the UI uses plain CSS tokens (light, dark, saved override), not Tailwind. P8-08 note: the live Gemini demo run hit free-tier 429/503 limits and fell back to templates with warnings; the `--no-ai` demo and the fake-LLM pipeline tests pass.
- 2026-11-10: P4-01 to P4-11, P5-01 to P5-06, P5-08, P5-10 (language module, payload guard, writers, verifier, humanizer, engine, renderer, fit loop, output writer, pipeline, layouts, photo and signature). Open from Phase 5: P5-07 and P5-09 need the generation UI/CLI.
- 2026-11-10: P3-01 to P3-07 (URL fetcher, JD extractor, language detection, slugs, gap detector, question batch and answer recording, duplicate check).
- 2026-11-08: P2-01 to P2-08 (text extraction, parsers, store, diff and confirm, CLI, UI profile page, answers log, personal-field gating).
- 2026-11-08: P1-01 to P1-08 (scaffold, config, errors and logging, models, LLM interface and adapters, FastAPI and CLI skeleton, fonts, quality tooling).
- 2026-11-07: P0-01 Six docs written (PRD, Architecture, Rules, Design, Tasks, Memory).

## In progress

- None.

## Decisions

| Date | Decision | Reason |
|------|----------|--------|
| 2026-11-16 | App UI is Swiss Editorial: warm-paper base, one teal accent, hairline rules instead of boxes, IBM Plex (Sans for text, Serif for titles and big numbers, Mono for payloads and paths) | The documents are the product; a calm typographic frame keeps them central. Plex is OFL, covers German, and replaces Inter, which read as a generic default |
| 2026-11-10 | The UI stays plain CSS tokens with a light/dark/system theme saved in `localStorage` (`theme.js`); Tailwind and HTMX are not used. A test (`test_contrast.py`) checks every token pair for WCAG AA in both themes | No Node on the machine; the CSS is small |
| 2026-11-10 | Letter verification: numbers, degrees and names must match the facts a paragraph cites, but a skill the candidate really has may appear in any paragraph. English exonyms of German places (Munich, Germany) are accepted when the German form is in the facts or the job text | Live runs stopped on false positives (REST, Munich) while still blocking invented skills |
| 2026-11-10 | `tailrd demo` and the UI keep demo data separate: the demo uses `data/demo` and `output/demo` | Never mix the made-up profile with the user's own |
| 2026-11-10 | The settings page edits only provider and model names in `.env`; API keys are never shown or edited in the UI. Changes need a restart | Keys stay out of the browser |
| 2026-11-10 | The CLI asks for each personal field (birth date, nationality, ...) unless `--yes` or `--personal` is given; the web options page shows them as unticked checkboxes | Personal data is opt-in per application |
| 2026-11-10 | The tracker sets `applied_on` once when status first becomes `applied` | Avoids overwriting the real date |
| 2026-11-10 | Layout and language are separate choices: all three CV layouts render in DE or EN (labels and dates come from the language module); letters default by language (`din5008_de`, `standard_en`). `preferred_layout` is optional (None = Lebenslauf for DE, International for EN) | Lets a German-style CV be used for an English application and keeps the "both languages" run simple |
| 2026-11-10 | Fit loop order is: smaller font down to the layout minimum first, then drop content (interests, projects, bullets of the least relevant jobs, certificates, whole jobs, never fewer than 2 jobs). Changed from the original doc order | Keeps content when a small font is enough |
| 2026-11-10 | The CV writer returns only wording; companies, titles, dates, schools come from the profile. Unsupported generated lines are repaired by the model twice, then replaced by the candidate's original wording (or removed). The letter raises `VerificationError` if claims stay unsupported | Never ship a fabricated claim, but do not block a whole run over one bullet |
| 2026-11-10 | `GuardedLlmClient` refuses any request containing the name, email, phone digits, street, birth date or photo/signature file names. The CV import path is not guarded because it must send the name | Enforces the privacy boundary in code, not only by convention |
| 2026-11-10 | `international_en` orders jobs by relevance, the other CV layouts chronologically (`experience_order` in the manifest) | Brief asks to lead with the most relevant experience; the German CV must be reverse-chronological |
| 2026-11-10 | Fonts and images are embedded as data URIs in the HTML so Chromium needs no file access; PDFs are checked after rendering (fonts embedded, text layer, only expected images) | Robust and verifiable |
| 2026-11-10 | With both languages the analysis file is also suffixed (`analysis_DE.md`); `jd.txt` is shared | Analysis depends on the CV language |
| 2026-11-10 | Gap questions are deterministic templates, not LLM-worded | Short, specific, testable and no extra LLM call; revisit if wording feels stiff |
| 2026-11-10 | The answers log records every answer; only answers with `save_to_profile` are reused for future jobs (`answered(only_saved=True)`). Skips are always remembered as known gaps. Only permit and language answers merge into the structured profile | Consent rule: nothing is kept for future use without the tick |
| 2026-11-10 | URL fetch validates DNS results before every hop but cannot pin the IP (residual DNS-rebinding window). When a proxy is used and local DNS fails for an external name, only the proxy resolves it and internal-looking names are still blocked | Needed when the network requires a proxy; acceptable for a local single-user app |
| 2026-11-10 | JD facts from the LLM must appear in the posting (company, reference, location, contact, keywords) or they are replaced by rule results; kinds of requirements come from rules when rules recognise them | Never trust unsupported model output |
| 2026-11-10 | `LlmClient` HTTP uses an explicit proxy (`TAILRD_HTTP_PROXY`) because httpx does not read the Windows system proxy | Verified on this network |
| 2026-11-08 | UI uses plain server-rendered forms plus about 40 lines of vanilla JS (`static/app.js`) that adds the session token and follows redirects. HTMX and Alpine are not used yet | No vendoring needed, fewer moving parts; revisit in Phase 7 if the crop and signature tools need more |
| 2026-11-08 | CV import sends the CV text to the LLM with email, phone and street address masked (`mask_contact`); contact details come from rules. The name and work history are necessarily sent | Parsing needs content; contact data does not |
| 2026-11-08 | LLM-parsed items are dropped when their company, institution, skill or year is not found in the CV text (grounding), with a warning | Never invent facts, also at import |
| 2026-11-08 | Single-field edits in the UI save directly (the form shows the field and the Save button is the confirmation); imports and re-imports always show a diff and need confirmation | A diff screen per field edit would be heavy; overwrites of many fields stay guarded |
| 2026-11-08 | `sanitize_component` and `write_atomic` live in `output/naming.py` and `fsutil.py` and are reused by the profile store | One place for naming and safe writes |
| 2026-11-08 | Document fonts are static instances (Regular, SemiBold, Bold, Italic) of Source Sans 3 built from the OFL variable font with `scripts/build_fonts.py`; Inter (variable) kept for the UI only | Static fonts embed more predictably in PDFs; Google Fonts repo only ships variable files |
| 2026-11-08 | Default model names live in `config.py` and are overridable in `.env`; they are unverified guesses until first live run | Provider model names change often |
| 2026-11-08 | `fonttools` is a runtime dependency (glyph check) | Used by the font registry |
| 2026-11-07 | UI: server-rendered Jinja2 + HTMX + Alpine.js + Tailwind (precompiled, vendored) instead of React or Streamlit | Offline, no runtime Node, accessible HTML, enough for crop and signature canvas; Streamlit too limiting for canvas tools and a11y |
| 2026-11-07 | PDF: HTML/CSS templates rendered by Chromium via Playwright, behind a `PdfRenderer` interface; WeasyPrint as optional adapter | "Add a layout with no code change" needs data-driven templates (reportlab would need code per layout); WeasyPrint needs GTK on Windows |
| 2026-11-07 | Storage: JSON for profile and answers, SQLite for tracker and run index | Profile must be human-readable and diffable |
| 2026-11-07 | Provider-agnostic own `LlmClient` (OpenAI-compatible, Anthropic, Ollama, Fake) instead of LangChain | Full control and visibility of the payload |
| 2026-11-07 | Providers: OpenAI, Anthropic, Gemini, Ollama. Gemini adapter built first (user has no API key, only a Google AI Pro subscription, which does not include API access; a Google AI Studio key is needed), Ollama second | User constraint |
| 2026-11-07 | Each application is stateless for the LLM: fresh payload per call, no chat history carried between jobs | Prevents cross-job leakage, cost growth, and rule dilution |
| 2026-11-07 | Scores are deterministic code; LLM only extracts and writes | Explainable, testable, honest |
| 2026-11-07 | Truthfulness enforced by fact ledger plus verifier with repair loop | Core constraint: never fabricate |
| 2026-11-07 | Contact data, photo, signature, and personal fields are merged at render time and never put in LLM payloads | Privacy-first |
| 2026-11-07 | Photo default follows the layout manifest: DE on, EN and ATS-Safe off; signature off in ATS-Safe | Per brief |
| 2026-11-07 | Golden PDF tests compare extracted text and geometry, not bytes | PDF bytes are not stable |
| 2026-11-07 | Tracker and duplicate-JD check are in the MVP (cheap); DOCX, version diff, more templates, OCR are backlog | Scope control |
| 2026-11-07 | A generated job ID is omitted from the subject line unless the user opts in | A fake "Kennziffer" would look like a fabricated reference |

## Release checklist (P8-09)

- [x] `scripts/check.ps1` green (ruff, format, mypy strict, pytest)
- [x] Coverage 94 percent on `src/tailrd` (target 85)
- [x] `pip-audit`: no known vulnerabilities (setuptools in the venv upgraded to 84.1.0; `pip-audit` added to dev dependencies)
- [x] Licences: runtime dependencies are MIT, BSD, Apache-2.0 or MIT-CMU; fonts Source Sans 3 and Inter are OFL with licence files in `src/assets/fonts`; Chromium is downloaded by Playwright, not bundled
- [x] README and CHANGELOG written
- [x] Create the first git commit (90458f5) and the release tag. `v0.1.0` points to the orphan commit f96c3fc, so the release is `v0.1.1` on `main`
- [ ] Rotate the Gemini key that was pasted into chat

## Known issues and open questions

- The generation UI blocks on one request (sync route, no streaming progress); the page shows a busy message. Fine for a single user; revisit if runs take longer than a minute.
- Axe accessibility scan not run (no Node); manual and automated contrast checks only (P7-04 open).
- Gemini free tier (verified 2026-11-09): `gemini-3.5-flash`, `gemini-3.1-flash-lite`, `gemini-3-flash-preview` work; pro models return 429 (no free quota); `gemini-2.5-*` are closed to new users; `gemini-3.8-flash` gave 503 (overloaded). Defaults now: extract `gemini-3.1-flash-lite`, write `gemini-3.5-flash`. Free-tier data may be used by Google to improve products.
- If your network needs a proxy, set `TAILRD_HTTP_PROXY` in `.env` (httpx does not read the Windows system proxy).
- The user pasted the Gemini key into chat; it should be rotated in Google AI Studio.
- Chromium (headless shell) is installed (2026-11-10); behind a proxy, download it with `HTTPS_PROXY` set. `scripts/chromium_check.py` prints a PDF and confirms umlauts are extractable; `tailrd doctor` is all green.
- No Node on this machine: Tailwind will use the standalone CLI binary (P7-01).
- Default model ids (for example `gemini-2.5-pro`) are not verified against the live APIs.
- Starlette warns that `httpx` in TestClient is deprecated in favour of `httpx2`; harmless for now.
- Validation messages in the UI come from pydantic and are technical (for example for dates); polish in P7-03.
- The rule-based parser handles the common "Title, Company, Location" plus date line layout; unusual CV layouts need the LLM.
- Chromium via Playwright requires a one-time `playwright install chromium`; confirm it works behind a proxy (see the proxy/index notes in user memory).
- Background removal approach (threshold or flood-fill vs a model) to be validated on real signature photos in P5-06.
- Synonyms dictionary scope for keyword matching (P6-01) is undecided.
- DIN 5008 geometry is "inspired by"; exact measurements to be reviewed visually in P5-04.
- The demo (P8-08) needs a reachable LLM provider or a local Ollama; otherwise it runs on `FakeLlmClient` and says so.

## Next steps

1. P7-03 (state screenshots) and P7-04 (axe or a manual keyboard pass) if time allows.
2. After each task: tick it in `Tasks.md`, add an entry here.

## Session log

- 2026-11-07: Session 1. Wrote all six docs. No code.
- 2026-11-08: Session 2. Phase 1 and Phase 2 done. Live `tailrd serve` verified in a browser: CV paste, review, save, add skill, edit validation error.
- 2026-11-09: Session 3. Gemini key configured; proxy support added; working free-tier models found.
- 2026-11-10: Session 4. Phase 3 done. Live Gemini run on both sample JDs matched expectations; CV date fallback added after the model skipped a date range.
- 2026-11-10: Session 5. Phases 4 to 7: generation, PDFs, scoring, generation UI and CLI, tracker, settings, theme, README, demo.
