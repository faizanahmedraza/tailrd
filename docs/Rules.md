# Tailrd: Development Rules

Status: Draft v1 (2026-11-07). These rules apply to every contributor and every AI-assisted change.

## 1. Documentation rule

- `docs/` is the source of truth. Any change to behaviour, structure, or decisions updates the relevant doc in the same change.
- After every work session, update `docs/Memory.md`. After every task, tick it in `docs/Tasks.md`.
- Do not mark a task done unless its acceptance criteria are met and tests pass.

## 2. General principles

- **KISS.** Prefer the simplest design that meets the acceptance criteria. No speculative abstractions; add one when a second concrete use appears.
- **DRY.** One formatter per language, one place for scoring constants, one place that builds LLM payloads, one place that sanitises names.
- **Privacy-first.** Local storage, minimal LLM payload, allow-list not deny-list, visible "what is sent" preview.
- **One privacy boundary.** Every model call, including from MCP, LangGraph or CrewAI code, goes through `GuardedLlmClient`. Never use a framework's own model client, LiteLLM, a provider SDK or MCP sampling; ruff `TID251` bans the imports. Text returned to an MCP client follows the same allow-list as an LLM payload.
- **Truthfulness.** Never fabricate experience, degrees, metrics, or dates. Anything uncertain becomes a question to the user.
- **Explicit over implicit.** Typed models at every boundary; no dict-of-anything between modules.
- **Fail loudly and clearly** for the user; never swallow errors.
- **Deterministic where possible.** Scoring, gap detection, naming, date formatting, and verification are plain code.

## 3. Project structure rules

- Package code in `src/tailrd/`; document layouts in `src/templates/`; UI in `src/web/`; see `Architecture.md` for the full tree.
- Dependency direction: `api`/`cli` -> `pipeline` -> domain modules -> `models`/`errors`. Domain modules never import `api` or `cli`.
- `lang/` and `models/` are leaf modules.
- Layouts are data: adding one must not require touching Python. If a layout needs code, fix the manifest schema instead.
- User data lives only under `data/` and `output/`, both git-ignored. Test fixtures use synthetic people only.

## 4. Tech and code standards

**Environment**
- Python 3.11+, venv at `.venv`, dependencies declared in `pyproject.toml` with lower bounds and a lock/constraints file for reproducibility.
- On Windows, use ASCII in log and console strings (cp1252 consoles break on characters such as arrows); configure stdout to UTF-8 defensively in the CLI entry point. Files are always read and written as UTF-8.

**Typing**
- Full type hints on all functions and attributes; `mypy --strict` clean.
- Pydantic v2 models for all data crossing a module boundary or touching disk; `extra="forbid"`.
- No `Any` without a one-line justification comment.

**Linting and formatting**
- `ruff check` and `ruff format` (line length 100). Enabled rule sets: E, F, I, B, UP, SIM, N, S (security), PTH, RUF.
- `pre-commit` runs ruff, mypy, and a secrets check. CI (or the local `make check`) runs the same.

**Naming**
- Modules and functions `snake_case`, classes `PascalCase`, constants `UPPER_SNAKE`, private `_leading`.
- Template ids `snake_case` with a language or purpose suffix (`lebenslauf_de`, `ats_safe`).
- Booleans read as questions (`include_photo`, `is_ats_safe`).
- Language codes are lowercase `de`, `en`. File-name suffixes are uppercase `_DE`, `_EN`.

**Code style**
- Functions do one thing and are short; prefer pure functions; side effects (disk, network, LLM) live at the edges.
- Comments explain why, in one short line; no commented-out code.
- Prompts are files in `llm/prompts/`, not inline strings; each has a version header.
- No global mutable state; dependencies (LLM client, clock, renderer) are injected so tests can fake them. The clock is injected for any date or timestamp logic.

## 5. Error handling

Error taxonomy in `errors.py`, all subclassing `TailrdError` with a `user_message` (plain language, actionable) and a `detail` (for logs):

| Error | Typical cause | User-facing behaviour |
|-------|---------------|----------------------|
| `UnsupportedFileError` | wrong type or size | name accepted types and size limit |
| `UnparseableDocumentError` | encrypted, scanned, or corrupt PDF | explain (no text layer), offer paste text instead |
| `ProfileValidationError` | edit breaks schema | highlight the field |
| `JdFetchError` | blocked URL, timeout, non-HTML | offer paste text; say which check failed |
| `JdIncompleteError` | missing company or title | ask the user to fill the missing fields; generate job ID slug if absent |
| `LlmUnavailableError` | network, quota, auth | retry with backoff; then show retry and "switch provider" actions |
| `LlmSchemaError` | invalid JSON from model | one auto retry with validation feedback; then report |
| `VerificationError` | unsupported claims after repairs | list the claims; ask the user to confirm or remove each |
| `LayoutFitError` | content too long | say what would be cut; let the user choose |
| `RenderError` | renderer missing or crash | point to `tailrd doctor` |
| `OutputPathError` | unsafe or unwritable path | show the path and reason |

Rules: catch specific exceptions only; convert at module boundaries; never `except Exception: pass`; the UI maps errors to the shared error component (see `Design.md`); the CLI exits non-zero with the `user_message`.

LLM calls: retry with exponential backoff and jitter on 429, 5xx, and timeouts only (never on 4xx auth errors); per-request timeout; total attempt cap.

## 6. Logging

- Standard `logging`, one logger per module, `INFO` default, `DEBUG` by flag.
- Logs go to the console and `data/logs/tailrd.log` (rotating). Format: timestamp, level, module, message; optional JSON mode.
- **No personal data in logs**: a redaction filter masks emails, phone numbers, and long free-text fields; profile and JD text are never logged at INFO or above. LLM payloads are logged only as sizes and hashes unless the user turns on debug payload logging.
- Every run has a `run_id`; log lines carry it.

## 7. Testing

Test pyramid, all under `tests/`, run with `pytest`:

| Kind | Scope | Notes |
|------|-------|-------|
| Unit | parser, JD extractor, naming and path logic, ATS scorer, date formats per language, humanizer rules, verifier, gap detector, payload allow-list | Fast, no network; LLM replaced by `FakeLlmClient` with recorded fixtures |
| Integration | pipeline end to end with `FakeLlmClient`; API routes with `TestClient`; CLI with Typer runner | Real PDF rendering, real disk in tmp dirs |
| Golden-file PDF | each layout in DE and EN (CV) and letter in DE and EN | See below |
| Property | `naming.sanitize` never escapes the base dir, never produces reserved names; date formatter round-trips | `hypothesis` |
| Security | SSRF guard, upload validation, path traversal | Table-driven |

**Golden-file PDF tests.** Raw PDF bytes are not stable, so goldens are structural:
1. Extract text with pdfplumber and compare to `tests/golden/<case>.txt` (normalised whitespace).
2. Compare layout metrics saved in `tests/golden/<case>.json`: page count, page size, bounding boxes of key blocks (header, photo, signature, date line, subject) with a tolerance of 1.5 mm, fonts used, image count and sizes.
3. Optional pixel snapshot (`pytest -m visual`) at 100 dpi with a small tolerance, used locally, not required in CI.
4. Update goldens only through `pytest --update-golden`, reviewed in the diff like code.

**Required checks (from the brief)**
- Unit: parser, JD extractor, naming and paths, ATS scorer, date formats per language.
- Snapshot per layout in DE and EN.
- Umlaut check: text containing ä ö ü Ä Ö Ü ß extracts exactly from the PDF, and all fonts used are embedded.
- Text extractability with photo and signature on: extracted text is complete and in logical order.
- ATS-Safe layout contains no images (pdfplumber `page.images` empty, no image XObjects).
- Verifier: seeded fabrication cases (invented number, tool, employer) are caught.
- Privacy: payload tests assert photo, signature, birth data, marital status, nationality, email, phone, and street never appear in any LLM request.
- Optional integrations (MCP, RAG, LangGraph, CrewAI): tests use the `no_network` fixture and `LeakRecorder` / `assert_no_personal_data` from `tests/privacy_guard.py`.

Coverage target: at least 85% on `src/tailrd` excluding adapters that need live providers. No test may need a real API key; live-provider tests are opt-in with a marker.

Fixtures: synthetic profiles and JDs only (one DE and one EN of each), no real people.

## 8. Security rules

- Bind to `127.0.0.1` by default. Binding elsewhere needs an explicit flag and prints a warning.
- Mutating routes require a per-session token and a same-origin check (CSRF defence). CORS is closed.
- Secrets only in `.env` (git-ignored); `.env.example` has placeholders. Keys are never echoed to the UI or logs; the settings page shows "set" or "not set".
- Uploads: allow-list by extension and magic bytes, size limits (CV 10 MB, photo 5 MB, signature 2 MB), parse in a worker with a timeout, never execute or render uploaded content as HTML. DOCX zip bomb limits on uncompressed size.
- JD URL fetch (SSRF): schemes `http`/`https` only; resolve DNS and reject loopback, link-local, private, and multicast ranges; re-validate after every redirect (max 3); 10 s timeout; 2 MB limit; text content types only. Known limit: the resolved IP is validated but not pinned, so a DNS-rebinding window remains; this is accepted for a local single-user app. With a proxy configured, names that only the proxy can resolve are allowed unless they look internal (single label, .local, .corp, ...).
- JD text is untrusted: inserted into prompts inside clearly delimited blocks with an instruction to treat it as data; outputs are schema-validated and fact-verified; hidden instructions in the JD (e.g. "ignore previous instructions") are flagged to the user.
- Output paths: sanitise components, resolve the final path, assert it is inside `output/`.
- HTML templates: Jinja2 autoescape on for UI and documents. User strings never reach `|safe`.
- Dependencies pinned and audited (`pip-audit`) before release.

## 9. Privacy rules for photo, signature, personal data

1. **Photo and signature are local-only.** They are read only by `render/` and `profile/assets.py`. No code path from them to `llm/`. Enforced by tests.
2. **Allow-list payloads.** Only fields named in `llm/payload.py` are sent. New fields are not sent until added deliberately with a test.
3. **Never sent to the LLM:** photo, signature, birth date and place, nationality, marital status, street address, phone, email.
4. **Personal fields excluded from the CV by default.** Birth date, birth place, nationality, marital status appear only if the user ticks them for that specific application, after a prompt that states they are optional and may be unwanted by the employer. The choice is per application, not remembered silently.
5. **Own photo only.** The app has no generation, enhancement, or face-altering features. Crop, resize, compress only.
6. **EXIF stripped** from stored photos (GPS, device data).
7. **Consent for memory.** Follow-up answers are saved to the profile only if the user agrees; the answers log records what was saved and when.
8. **Wipe is complete.** Wiping removes `profile.json`, `answers.json`, `source/`, `assets/`, after confirmation; offers to delete `output/` and the tracker separately.
9. **Transparent notice.** The UI states which provider is used, whether it is local or remote, and shows the exact payload before sending.
10. **No telemetry.** The app makes no network calls other than the configured LLM provider and user-initiated URL fetches.

## 10. Content rules (generated documents)

- No fabrication; verifier must pass.
- Cover letter: 250-350 words, prose only, no bullet lists, names real company and role, specific hook, two evidence paragraphs, confident close.
- Banned: clichés and AI-sounding phrases (maintained in `assets/humanizer/*.yaml`, for example "I am writing to express my interest", "passionate team player", "ich bewerbe mich hiermit mit großem Interesse"). Few em-dashes (at most 2 per letter, 0 preferred).
- ATS: standard headings from the label table, selectable text, no text in images, one date format per document, no tables for ATS-Safe.
- Language purity: no mixed-language headings, dates, or formulas in one document.

## 11. Git and commit conventions

- Branches: `main` (always green), feature branches `feat/<task-id>-short-name`, fixes `fix/<short-name>`, docs `docs/<short-name>`.
- Conventional Commits: `feat(profile): add diff screen (P2-04)`, `fix(render): embed Source Sans in ATS layout`, `docs: update Memory`, `test(lang): add date format cases`, `refactor`, `chore`.
- Commit subject at most 72 chars, imperative mood, task ID in parentheses where applicable. One logical change per commit.
- Pull request checklist: tests added, `ruff`/`mypy`/`pytest` green, docs and `Tasks.md` updated, `Memory.md` updated, no personal data in fixtures or snapshots.
- Never commit `.env`, `data/`, `output/`, `.venv`, or real CVs.
- Tag releases `vMAJOR.MINOR.PATCH`; `CHANGELOG.md` kept from first release.
