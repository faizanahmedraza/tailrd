# Tailrd: Architecture

Status: v3 (2027-01-01), aligned with `1.2.0` (multi-profile isolation, MCP agent writer, Gmail per profile, quick go/no-go checks, and hidden-text / copied-passage guards).

## 1. System architecture

Single local process: a FastAPI app serves both the JSON API and the server-rendered UI; the CLI calls the same service layer. No component talks to the network except the LLM client and the optional JD URL fetcher.

```mermaid
flowchart LR
    subgraph Client
        UI["Web UI (Jinja2 + vanilla JS)"]
        CLI["CLI (Typer)"]
    end

    subgraph App["Tailrd process (127.0.0.1)"]
        API["FastAPI routes"]
        SVC["Service layer (pipeline.py)"]

        subgraph Domain
            PROF["profile: parser, store, diff, answers, assets"]
            JD["jd: fetcher, extractor"]
            GAP["gaps: detector, service, suggest"]
            GEN["generate: cv_writer, letter_writer, humanizer, verifier, fitter"]
            LANG["lang: detect, labels, dates, closings"]
            SCORE["scoring: ats, recommendation, interview, prep, report"]
            REND["render: template engine, pdf renderer, fonts"]
            OUT["output: naming, writer"]
            TRK["tracker"]
        end

        LLM["llm: provider interface, retry, payload builder"]
    end

    subgraph Disk["Local disk"]
        PFILES["data/profile/ (profile.json, answers.json, source/, assets/)"]
        DB["data/tailrd.db (SQLite: applications, runs)"]
        OFILES["output/"]
        TPL["src/templates/"]
    end

    EXT["LLM provider (Gemini / OpenAI-compatible / Anthropic / Ollama)"]
    WEB["Job page (optional URL intake)"]

    UI --> API
    CLI --> SVC
    API --> SVC
    SVC --> PROF
    SVC --> JD
    SVC --> GAP
    SVC --> GEN
    SVC --> SCORE
    SVC --> REND
    SVC --> OUT
    SVC --> TRK
    GEN --> LLM
    PROF --> LLM
    JD --> LLM
    GAP --> LLM
    SCORE -.->|"deterministic, no LLM for scores"| SCORE
    LLM -->|"allow-listed text only"| EXT
    JD -->|"guarded fetch"| WEB
    PROF --> PFILES
    TRK --> DB
    REND --> TPL
    REND -->|"local assets only"| PFILES
    OUT --> OFILES
    GEN --> LANG
    REND --> LANG
```

Key invariants:

1. The LLM client receives only a `LlmPayload` built by `llm/payload.py` from an allow-list. Photo, signature, birth data, marital status, nationality, and contact details are never in it.
2. Scores are deterministic code, not LLM opinions. The LLM only extracts and writes.
3. Every generated document passes through the verifier before rendering.
4. Photo and signature are injected by the renderer from local files, after generation.

## 2. File and folder structure

```
tailrd/
  docs/                      PRD, Architecture, Rules, Design, Tasks, Memory
  src/
    tailrd/                  Python package
      config.py              settings from env and defaults (pydantic-settings)
      settings_store.py      changes a few settings in .env without touching other lines
      errors.py              error taxonomy
      extras.py              optional AI integrations (pip extras) and their install hints
      logging_setup.py       redacting logger
      paths.py  fsutil.py  textutil.py     shared paths, atomic writes, text normalising
      skills.py              skill vocabulary and synonyms (JD reading, gaps, scoring)
      ai_status.py           can the configured AI model be used right now, and if not, why
      doctor.py              checks behind `tailrd doctor`
      cli.py                 Typer entry point; cli_apply.py, cli_job.py, cli_profile.py,
                             cli_tracker.py, cli_search.py, cli_rag.py, cli_common.py hold the commands
      apply.py               steps shared by CLI and UI: answers, options, payload preview
      backup.py              one ZIP with all user data and settings, and its restore
      pipeline.py            one run: write -> verify -> render -> fit -> score -> save
      models/                pydantic models
        base.py  profile.py  jd.py  gaps.py  documents.py  analysis.py  application.py
        review.py
      profile/
        extract_text.py      PDF/DOCX/TXT -> text
        ocr.py               optional local OCR for scanned PDFs (Tesseract)
        parser.py            text -> Profile (LLM with rule-based fallback)
        rules.py  dateparse.py   rule-based CV reading and date parsing
        store.py             atomic JSON read/write, wipe
        registry.py          several profiles, the active one, what a complete switch separates, TAILRD_PROFILE
        service.py           profile use cases shared by API and CLI
        diff.py              structural diff for the review screen
        edit.py              edit single fields by path
        choices.py           fixed choices for select fields
        views.py             what may appear in a CV (personal fields are opt-in)
        answers.py           answers log
        assets.py            photo and signature handling (crop, compress, background removal)
        documents.py         additional documents and portal form-fill helpers (local only)
      jd/
        intake.py            job text from pasted text or a link
        fetcher.py           guarded URL fetch
        html_text.py         HTML to readable text
        extractor.py         text -> JobDescription (LLM, checked against the posting)
        rules.py             rule-based job reading (kinds, seniority, fallback parse)
        slug.py              job ID generation
        dupes.py             same-job detection (text hash)
        drafts.py            jobs started but not generated yet (data/drafts/)
      search/
        models.py            SearchPreferences, JobCandidate, VerifiedJob, SearchRun
        store.py             saved search preferences (data/job_search.json)
        cache.py             single-slot SQLite cache for the latest search run (replaced on search, cleared on clear)
        boards.py            keyless public job board APIs (Arbeitnow, Remotive, Himalayas, Bundesagentur)
        finder.py            preference-only prompt -> remote AI web search
        verify.py            plain-code URL fetch, JobPosting JSON-LD / text check, dedupe
        service.py           remote-AI gating + search orchestration
      essays/                answers to open application questions, saved in the job's folder
        service.py  store.py
      mail/                  read-only Gmail check for the tracker (rules, no AI)
        gmail.py  classify.py  match.py  models.py  service.py  accounts.py (own account per profile)
      gaps/
        detector.py          deterministic requirement vs profile comparison
        service.py           records the answers to a question batch
        suggest.py           optional AI answer options, grounded in the fact ledger
      generate/
        cv_writer.py         profile + JD -> CvContent
        letter_writer.py     -> LetterContent
        answer_writer.py     answers to free-text application questions
        role_advisor.py      best-fit roles and Master CV
        humanizer.py         banned-phrase flags + rewrite pass
        verifier.py          fact check against the ledger and answers
        fitter.py            page-fit loop
      lang/
        detect.py  labels.py  dates.py  closings.py  names.py  places.py
      llm/
        base.py              LlmClient protocol, request/response types
        factory.py           builds the configured client
        openai_compat.py  anthropic.py  gemini.py  ollama.py  fake.py
        http.py  retry.py    shared HTTP helpers, exponential backoff with jitter
        payload.py           fact ledger (allow-list), request guard, preview
        prompt_loader.py     loads versioned prompt files
        prompts/             *.md, one per task
      render/
        engine.py            template discovery, Jinja2 env
        manifest.py          layout manifest model
        context.py           the fixed variables a layout can use
        pdf.py               PdfRenderer protocol, PDF analysis and checks
        chromium.py          Playwright renderer
        fonts.py             font registry and embedding check
        preview.py           PNG previews of layouts from made-up data
        docx_export.py  docx_kit.py   Word files that follow the layout
      scoring/
        constants.py  ats.py  recommendation.py  interview.py  nextsteps.py  prep.py  report.py
      mcp_server/            MCP server (extra [mcp]), see section 15
        service.py           tools as plain functions, guard_output on every result
        server.py            MCPServer wiring, annotations, consent, resources, prompt
      rag/                   retrieval over the user's own facts (section 15)
        corpus.py  index.py  embed.py  retriever.py  evidence.py  similar.py  eval.py
      graph/                 LangGraph engine (extra [graph], section 15)
        generation.py        one application run as a graph (in memory)
        flow.py              job flow with interrupts, checkpointed in data/graph.db
      review/                review panel, second opinions (section 15)
        panel.py             critics, built-in engine, fact check of proposed wording
        crew.py              the same critics as a CrewAI crew (extra [crew])
      output/
        naming.py            sanitising, file and folder names
        writer.py            atomic writes, application folder and upload-ready copies
        mirror.py            optional copy of the output folder (link folder)
      tracker/
        db.py  repo.py  export.py (CSV)  compare.py (CV diff)  lookup.py (by company)
        shared.py            one application per job for profiles that share a mailbox
      api/
        main.py              app factory, security middleware, browser caching (versioned static files kept, pages no-store)
        routes_profile.py  routes_profiles.py  routes_assets.py  routes_jobs.py  routes_generate.py
        routes_layouts.py  routes_answers.py  routes_roles.py  routes_search.py  routes_tracker.py
        routes_mail.py  routes_settings.py
        profile_view.py  profile_forms.py  review_form.py   view models and form specs
    templates/               DOCUMENT layouts, data-driven
      cv/                    lebenslauf_de, international_en, ats_safe, modern_two_column,
                             academic_compact, executive_banner, dark_sidebar, minimal_centered
      letter/                din5008_de, standard_en, modern_letter, minimal_letter
    web/
      templates/             UI pages (Jinja2)
      static/                app.css, app.js, assets.js, notify.js, theme.js, tour.js (no build step); art/ (the Home picture)
    assets/
      fonts/                 document fonts (Source Sans 3 and others) and ui/ (Barlow and IBM Plex Mono for the app), OFL licences
      humanizer/             banned_en.yaml, banned_de.yaml
      preview/               made-up CV, job and letter text for layout previews
      rag_eval/              made-up cases for `tailrd rag eval`
  tests/
    unit/  integration/  golden/  fixtures/
  scripts/                   check.sh, check.ps1, hooks/ (agent guardrails), ui_art/ (Home picture, Blender) and developer helpers
  data/                      git-ignored, user data
    profile/                 profile.json, answers.json, source/, assets/ (more profiles: profiles/<name>/)
    drafts/                  jobs started but not generated
    tailrd.db                application tracker
    job_search.json          saved job search preference sets (no job listings stored)
  output/                    git-ignored
    <Company>/CV_<FullName>.pdf, CoverLetter_<FullName>.pdf   to apply with
    <Company>/<Role>[_<JobID>]/                               this job: PDFs, analysis.md, jd.txt
  samples/                   sample profile, sample JDs (DE and EN)
  .env.example  pyproject.toml  README.md
```

Note: `src/templates/` holds document layouts (what the PDF looks like). `src/web/templates/` holds the app UI. They are intentionally separate.

## 3. How modules connect

- `pipeline.py` is the only orchestrator. API routes and CLI commands are thin and call it.
- Domain modules depend on `models/` and `errors.py` only; they never import from `api/` or `cli`.
- `llm/` is called by `profile.parser`, `jd.extractor`, `gaps.suggest`, `generate` (`cv_writer`, `letter_writer`, `answer_writer`, `role_advisor`, `humanizer`), `review` and `search.finder`. Everything else, including all scoring, is pure Python.
- `render/` receives fully-resolved content models plus asset paths; it does no content decisions.
- `lang/` is a leaf module used by generate, render, scoring, output.

## 4. End-to-end workflow

```mermaid
sequenceDiagram
    actor U as User
    participant UI as UI/CLI
    participant P as pipeline
    participant JD as jd
    participant G as gaps
    participant L as llm
    participant W as generate
    participant R as render
    participant S as scoring
    participant O as output

    U->>UI: paste JD text or URL
    UI->>P: start_application(jd_input)
    P->>JD: fetch (if URL), extract
    JD->>L: extraction request (JD text only)
    L-->>JD: JobDescription JSON
    P->>P: detect language, duplicate-JD check
    P->>G: detect gaps(profile, jd, answers log)
    G-->>UI: question batch (or none)
    U->>UI: answers / skip / consent to save
    UI->>P: confirm options (lang, layout, photo, signature, place/date, personal fields)
    P->>UI: LLM payload preview
    U->>UI: approve
    loop per chosen language
        P->>W: write CvContent and LetterContent
        W->>L: generation requests
        W->>W: humanize, verify (retry on failure)
        P->>R: render PDFs (fit loop)
    end
    P->>S: score, recommend, estimate, next steps, prep
    P->>O: write archive and upload-ready copies, analysis.md, jd.txt
    P->>UI: report and file links
```

## 5. Tech stack and reasons

| Area | Choice | Reason | Alternatives considered |
|------|--------|--------|-------------------------|
| Language | Python 3.11+ in a venv | Best ecosystem for parsing, PDF, LLMs; typing support | Node/TypeScript: weaker PDF/doc parsing libs |
| API | FastAPI + Pydantic v2 | Typed models shared by API, storage, LLM schemas; async; auto docs | Flask: no native typing/validation |
| UI | Server-rendered Jinja2 + a little vanilla JS + CSS tokens (Tailwind optional later; no Node on the dev machine) | Local-first, no Node build chain for runtime, works offline, accessible HTML by default, enough interactivity for crop and signature canvas | React + Tailwind: more tooling and a second type system. Streamlit: fast MVP but poor control of accessibility, canvas-based crop/draw, and layout; awkward for wizard state |
| CLI | Typer | Typed, shares service layer | argparse: more boilerplate |
| LLM | Own `LlmClient` protocol; adapters for Gemini, OpenAI-compatible, Anthropic, Ollama | Provider-agnostic; OpenAI-compatible covers many vendors and local servers; Ollama gives offline mode | LangChain: heavy abstraction, hides prompts and payloads, conflicts with the "show exactly what is sent" rule |
| Parsing | pdfplumber (primary), pypdf (fallback), python-docx, plain text | Good text and layout extraction; pure Python | Scanned PDFs: optional local OCR with Tesseract (`profile/ocr.py`), otherwise a clear error |
| Templates | Jinja2 + HTML/CSS per layout, with `manifest.json` | A layout is a folder; adding one needs no code change; CSS gives precise control (mm, pt) | reportlab: layouts require Python code per template, which breaks the "no code change" requirement |
| HTML to PDF | Chromium via Playwright, behind a `PdfRenderer` interface | Chromium gives reliable fonts, selectable text, and installs cleanly on Windows. WeasyPrint was considered (lighter, but needs GTK/Pango, which is painful on Windows) and not built | xhtml2pdf: weak CSS support. wkhtmltopdf: unmaintained |
| Images | Pillow; rembg-free background removal (threshold/flood-fill on near-white or alpha) | Small, local, no model download; for stubborn cases the user supplies a transparent PNG | rembg: large model download, heavier |
| Storage | JSON files for profile and answers (human-readable); SQLite for tracker and run index | Profile must be diffable and editable by hand; tracker needs queries | All-SQLite: not human-readable; all-JSON: poor for tracker |
| Settings | pydantic-settings, `.env` | Typed, API keys stay out of code | |
| Language detection | Small stop-word heuristic (DE/EN) with `langdetect` as tie-break | Only two languages; no heavy model | fastText: unnecessary |
| Tests | pytest, pytest-asyncio, pdfplumber for PDF assertions, syrupy-style golden helpers | See Rules.md | |
| Quality | ruff (lint + format), mypy strict, pre-commit | One toolchain, fast | |

## 6. Data models (Pydantic, abridged)

All models are `BaseModel` with `extra="forbid"`; the schema is versioned (`schema_version`).

```python
class Contact(BaseModel):
    full_name: str
    email: str | None
    phone: str | None
    address: Address | None  # street, postal_code, city, country
    links: list[Link]  # label, url


class Experience(BaseModel):
    id: str  # stable, used by the verifier and fact ledger
    company: str
    title: str
    location: str | None
    start: PartialDate  # year, month|None
    end: PartialDate | None  # None = present
    bullets: list[Bullet]  # text, metrics: list[str] (user-supplied only)
    technologies: list[str]


class Education(BaseModel):
    id: str
    institution: str
    degree: str
    field: str | None
    start: PartialDate | None
    end: PartialDate | None
    grade: str | None
    notes: list[str]


class Project(BaseModel):
    id: str
    name: str
    description: str
    technologies: list[str]
    url: str | None
    bullets: list[Bullet]


class Skill(BaseModel):
    name: str
    category: str | None
    level: str | None
    years: float | None


class Certification(BaseModel):
    id: str
    name: str
    issuer: str | None
    date: PartialDate | None


class LanguageSkill(BaseModel):
    language: str
    level: str  # CEFR (A1-C2) or "native"


class Extras(BaseModel):
    work_authorization: str | None
    location: str | None
    notice_period: str | None
    salary_expectation: str | None
    earliest_start: str | None


class Personal(BaseModel):  # optional, excluded from CV by default
    birth_date: date | None
    birth_place: str | None
    nationality: str | None
    marital_status: str | None
    photo_path: str | None
    signature_path: str | None


class Preferences(BaseModel):
    preferred_language: Literal["de", "en", "both"] = "en"
    preferred_layout: str = "international_en"
    default_place: str | None  # city for the date line


class Profile(BaseModel):
    schema_version: int
    contact: Contact
    summary: str | None
    experience: list[Experience]
    education: list[Education]
    projects: list[Project]
    skills: list[Skill]
    certifications: list[Certification]
    languages: list[LanguageSkill]
    interests: list[str]
    extras: Extras
    personal: Personal
    preferences: Preferences
    updated_at: datetime


class AnswerRecord(BaseModel):  # data/profile/answers.json
    id: str
    question_key: str
    question: str
    answer: str | None
    status: Literal["answered", "skipped"]
    save_to_profile: bool
    applies_to: str | None  # profile path if merged
    created_at: datetime
    job_ref: str | None


class JobDescription(BaseModel):
    company: str
    role_title: str
    job_id: str
    job_id_generated: bool
    location: str | None
    seniority: Literal["intern", "junior", "mid", "senior", "lead", "unknown"]
    must_have: list[Requirement]  # text, kind: tool|cert|language|permit|years|domain|soft
    nice_to_have: list[Requirement]
    keywords: list[str]
    responsibilities: list[str]
    contact_person: str | None
    language: Literal["de", "en"]
    no_photo_requested: bool
    raw_text: str
    source_url: str | None


class Gap(BaseModel):
    requirement: Requirement
    reason: Literal["missing", "ambiguous", "level_unknown", "years_unknown", "metric_missing"]
    question: Question | None


class ApplicationOptions(BaseModel):
    language: Literal["de", "en", "both"]
    layout: str  # template id
    include_photo: bool
    include_signature: bool
    place: str
    date: date
    include_personal: set[Literal["birth_date", "birth_place", "nationality", "marital_status"]]
    include_interests: bool
    attachments: list[str]
    start_date: str | None


class CvContent(BaseModel):  # language-specific, renderer input
    language: Literal["de", "en"]
    summary: str | None
    sections: list[Section]  # ordered; each item carries source_ids for the verifier
    page_target: Literal[1, 2]


class LetterContent(BaseModel):
    language: Literal["de", "en"]
    subject: str
    salutation: str
    paragraphs: list[str]  # 3-4 paragraphs, prose only
    closing: str
    word_count: int


class AtsReport(BaseModel):
    score: int
    breakdown: dict[str, int]
    matched: list[str]
    missing: list[str]


class Analysis(BaseModel):
    ats: AtsReport
    recommendation: Literal["Strong Yes", "Yes", "Maybe", "No"]
    reasons: list[str]
    keyword_match: Literal["Low", "Medium", "High"]
    keyword_match_range: tuple[int, int]
    interview_chance: str  # from the tracker, "about 1 in 90"
    interview_note: str
    next_steps: list[NextStep]
    prep: InterviewPrep


class Application(BaseModel):  # tracker row
    id: int
    company: str
    role: str
    job_id: str
    jd_hash: str
    status: Literal["draft", "applied", "interview", "offer", "rejected", "withdrawn"]
    applied_on: date | None
    notes: str
    run_dir: str
    created_at: datetime
```

## 7. LLM integration

**Interface**

```python
class LlmClient(Protocol):
    def complete_json(self, req: LlmRequest, schema: type[T]) -> T: ...
    def complete_text(self, req: LlmRequest) -> str: ...
```

- Adapters: `gemini`, `openai_compat` (base URL configurable, so it also works with local servers), `anthropic`, `ollama`, and `fake` (deterministic, used in tests). `ai_status.py` says whether the configured one can be used right now; an Ollama that is not running or lacks the model counts as no AI.
- Structured outputs: every task has a Pydantic schema; responses are validated; on a schema failure the client retries once with the validation error appended.
- Retry: exponential backoff with jitter on 429/5xx/timeouts (default 4 attempts, 1s base, 20s cap). Failure raises `LlmUnavailableError` with a clear user message and the option to retry or switch provider.
- Prompts: versioned markdown files in `llm/prompts/`, one per task and language. Prompt version is recorded in `analysis.md` metadata.

**Payload builder (privacy boundary)**

`llm/payload.py` builds each request from an allow-list:

| Sent | Never sent |
|------|-----------|
| JD text, profile summary, experience, education, projects, skills, certifications, languages, relevant extras (work authorization, location), confirmed answers | Photo, signature, birth date and place, nationality, marital status, street address, phone, email, file paths, API keys |

Name and contact details are merged by the renderer after generation. The UI shows the exact serialised payload before the first send per application ("What will be sent"), with a local/remote indicator for the provider.

**Truthfulness: fact ledger and verifier**

1. The writer prompt receives the profile as a numbered ledger (`exp-1.bullet-2`, ...) and must return, per output item, `source_ids`.
2. Rules in the prompt: use only ledger facts; reword and reorder freely; no new numbers, names, tools, dates, degrees, or employers; unknown things become questions, not claims.
3. `verifier.py` extracts numbers, percentages, dates, capitalised entities, tool names, and degree words from the output and checks each against the ledger plus confirmed answers (language-aware: "Mio." vs "million", month names). Unsupported items produce a `VerificationIssue`; the writer is re-invoked with the issues (max 2 repairs); if still failing the run stops and lists the unsupported claims for the user to confirm or remove.
4. Keyword mirroring is allowed only for terms the profile supports (matching by normalised synonyms in a small local dictionary plus exact match).

**Humanizer pass**

1. Deterministic scan against `banned_en.yaml` / `banned_de.yaml` (phrases, regex), plus structure checks: letter has no bullet lists, word count 240-350 (a letter that is still short after the repairs gets up to two more requests for the missing words, taken only when no other check gets worse), em-dashes at most 2, sentence-length variance above a threshold, no sentence starts repeating more than twice, active-voice heuristic.
2. Flagged spans are sent for a rewrite request (only the span and surrounding sentence, plus ledger facts); the result is re-scanned and re-verified. Max 2 passes; remaining flags are shown in the report rather than silently shipped.
3. The report lists what was changed, so the user can see the voice edits.

**Language handling**

Each language is generated in its own LLM call chain with the target language and its prompts; it is never produced by mixing. For "both", the pipeline runs twice and writes `_DE` and `_EN` outputs.

## 8. PDF pipeline

```
CvContent / LetterContent  +  ApplicationOptions  +  assets (local paths)
        |
        v
 template engine: pick template by id, validate manifest vs options
        |
        v
 Jinja2 render -> HTML (+ template CSS, fonts via @font-face from src/assets/fonts)
        |
        v
 PdfRenderer (Chromium/Playwright): A4, print backgrounds off, no headers/footers,
 tagged PDF where supported, fonts embedded, text selectable
        |
        v
 fit loop: pdfplumber page count + overflow check
   CV: only when the user ticks "Keep the CV on one page" (default: no limit, rendered once at the layout font size)
   1. if pages > 1: reduce the font in 0.25 pt steps down to the layout minimum
   2. then drop lowest-relevance content, one piece per render: interests, projects, extra bullets, certificates, whole jobs (at least 2 jobs are kept)
   3. then fail with "content too long" and tell the user to shorten the profile or untick the option
   Cover letter: same font step down to one page; if it still overflows, a second page is used at the normal font size and a warning is shown (nothing is dropped)
        |
        v
 post-checks: fonts embedded, text extractable (non-empty, umlauts intact),
 image count matches expectation (ATS-Safe: 0; others: photo and/or signature only)
        |
        v
 output writer: temp file -> atomic rename
```

Photo handling: stored cropped 3:4; embedded at 35 x 45 mm, resampled to about 300 dpi equivalent and JPEG-compressed (quality 85, max about 150 KB). Signature: PNG with alpha, trimmed, embedded at max 45 x 15 mm.

PDF metadata: title "<CV|Cover letter> <Full name>", author full name, no tool fingerprint beyond producer. Creation date is whatever the engine sets; tests never compare raw bytes.

## 9. Template engine

A template is a folder in `src/templates/<kind>/<id>/`:

```
manifest.json     layout.html.j2     style.css     (optional) partials/
```

`manifest.json`:

```json
{
  "id": "lebenslauf_de",
  "kind": "cv",
  "name": "Lebenslauf (DE)",
  "languages": ["de"],
  "page": {"size": "A4", "margin_mm": {"top": 18, "right": 18, "bottom": 18, "left": 20}},
  "font": {"family": "Source Sans 3", "size_pt": 10, "min_size_pt": 9},
  "photo": {"supported": true, "default": true, "size_mm": [35, 45], "position": "top-right"},
  "signature": {"supported": true, "default": true, "position": "end"},
  "images_allowed": ["photo", "signature"],
  "ats_safe": false,
  "sections": ["personal", "experience", "education", "skills", "languages", "interests", "place_date_signature"],
  "personal_fields_allowed": ["birth_date", "birth_place", "nationality", "marital_status"],
  "max_pages": 2
}
```

- On startup the engine scans `src/templates/`, validates each manifest with a Pydantic model, and registers the template. The UI layout picker and CLI `--layout` list come from this registry. Adding a layout = adding a folder.
- Templates receive a fixed, documented context: `cv`, `labels` (language labels), `fmt` (date and number formatters), `contact`, `assets` (resolved URLs or None), `options`. No template can read the profile directly, which keeps personal data gating in one place.
- Option defaults (photo, signature) come from the manifest; the profile may override the default layout; the user overrides per application.
- Per-language defaults: the DE layout defaults the photo to on; `international_en` and `ats_safe` to off; `ats_safe` forbids images (manifest `images_allowed: []`, enforced by the renderer post-check).

## 10. Asset store

`data/profile/assets/`: `photo.<ext>`, `signature.png`. Created by `profile/assets.py`:

- Photo upload: type check by magic bytes (JPEG, PNG, WebP), size limit (default 5 MB in, EXIF orientation applied, EXIF stripped), 3:4 crop tool in the UI (canvas-based, returns crop box; server crops with Pillow), output stored compressed.
- Signature: upload transparent PNG, or draw on a canvas (UI sends a PNG data URL). Server: if no alpha channel, convert near-white to transparent, trim to bounding box, downscale to max width.
- The asset store has no LLM dependency; `payload.py` has no code path that reads these files. A unit test asserts that no payload ever contains photo/signature bytes or paths.
- Wipe removes assets too, with confirmation.

## 11. Language module

`lang/` provides, for `de` and `en`:

| Concern | Implementation |
|---------|----------------|
| Detection | `detect(text) -> (lang, confidence)`; stop-word score for DE/EN, tie-break with `langdetect`; UI shows the proposal and allows override DE/EN/both |
| Labels | Section headings and field labels (DE: Berufserfahrung, Ausbildung, Kenntnisse, Sprachen, Projekte, Zertifikate, Interessen, Persönliche Daten; EN: Experience, Education, Skills, Languages, Projects, Certifications, Interests, Personal details) |
| Dates | DE: `TT.MM.JJJJ` for full dates, `MM/JJJJ` for periods; "heute" for open end. EN: `Mon YYYY` for periods ("Mar 2022"), "Present". The letter date line uses the long form in each language (DE `07.11.2026`, EN `7 November 2026`). One formatter per language; templates cannot format dates themselves, so the two languages cannot mix. |
| Closings | DE: "Mit freundlichen Grüßen"; EN: "Kind regards". Salutations: with contact person "Sehr geehrte Frau X," / "Sehr geehrter Herr X," (if gender unknown, "Guten Tag Vorname Nachname,"); without: "Sehr geehrte Damen und Herren," / "Dear Hiring Team,". With contact person in EN: "Dear Ms/Mr X," only if the title is known, else "Dear First Last,". |
| Subject line | DE: "Bewerbung als <Titel> (Kennziffer <JobID>)"; EN: "Application for <Title> (Ref. <JobID>)". If the job ID was generated, the reference is omitted unless the user opts in. |
| Place and date | "<City>, <date>" using the language formatter; default today and the profile city, overridable |

## 12. Output and naming

`output/naming.py`: sanitise by Unicode-normalising, keeping letters including umlauts, digits, `-` and `_`, replacing others with `-`, collapsing repeats, trimming to 60 chars, and rejecting reserved Windows names (CON, NUL, ...). Path traversal is impossible because only the sanitised component is joined to a resolved base path and the result is asserted to be inside `output/`.

Per application: `output/<Company>/<Role>[_<JobID>]/{CV_..., CoverLetter_..., analysis.md, jd.txt}` (PDFs only; the job id is left out when the posting has none) and the copies to apply with in the company folder `output/<Company>/CV_<FullName>[_DE|_EN].pdf|.docx` and `output/<Company>/CoverLetter_<FullName>[_DE|_EN].pdf|.docx`, so several companies can be worked on at once (nothing is written to the output root). Archive files get the `_DE`/`_EN` suffix too when both languages are chosen. Writes use temp file plus atomic rename. The folder name has no timestamp, so every run of the same role at a company (generate, adjust options, add missing keywords) replaces the files of the last one and removes files the new run no longer makes; the copies in the company folder are always overwritten (by the latest role of that company).

## 13. Scoring (deterministic)

| Component | Weight | Method |
|-----------|-------:|--------|
| Keyword match | 45 | must-have weighted 2x, nice-to-have 1x, normalised synonyms, matched against the final CV text |
| Section structure | 20 | standard headings present for the chosen language, order sane, contact present |
| Formatting | 15 | text extractable, single column or safe table use, consistent dates, no images in ATS-Safe, page count within target |
| Seniority and experience fit | 20 | JD seniority and years vs profile years, relevance of recent roles |

Recommendation from score plus must-have coverage and hard blockers (work permit, mandatory language level, mandatory certification): Strong Yes, Yes, Maybe, No, with 3-5 reasons generated from the factors. A job one level above the candidate's experience is at most Yes, two levels above at most Maybe, and Strong Yes needs the years the posting asks for; student jobs, internships and thesis work count up to junior level only (`regular_years`). Keyword match is a banded estimate (Low / Medium / High with a % range) derived from the same factors; it is not a chance. Interview chance comes from the user's own tracker (`tracker/replies.py` `past_results`): interviews per finished application, for jobs with a similar title when there are at least 50 of them, else for all jobs, and "not enough results yet" below 20. Constants live in one config module and are covered by unit tests.

## 14. Security and privacy summary

Server binds to 127.0.0.1; Origin check plus per-session token on mutating routes; uploads validated by magic bytes and size; URL fetch SSRF-guarded; JD treated as untrusted data; `.env` for keys, git-ignored; logs redact profile content. Details in `Rules.md`.

## 15. Optional AI integrations

MCP server, local RAG, LangGraph orchestration and a review panel (CrewAI) are pip extras: `tailrd[mcp]`, `[rag]`, `[graph]`, `[crew]`. `tailrd.extras` reports them (`doctor`) and `require()` raises a `ConfigError` with the install command. Without an extra, or with `--no-ai`, Tailrd behaves as before; the base app imports none of them.

They keep the invariants of section 1:

1. **One privacy boundary.** Every model call goes through `GuardedLlmClient`. No framework model client (LangChain chat models, CrewAI's LiteLLM `LLM`, MCP sampling) calls a provider. Ruff `TID251` bans those modules and the provider SDKs.
2. **Nothing invented.** Generated text and proposed wording pass `generate/verifier.py`. Retrieval and agents select or criticise evidence; they never add facts.
3. **Scores stay deterministic.** RAG hints and review notes never change ATS, recommendation or interview scores (tested: identical analyses with and without them).
4. **Visible payload.** The "what is sent" preview equals what is sent, including the selected subset of facts.

Tests for all four use `tests/privacy_guard.py`: `no_network` (loopback only, DNS blocked, records attempts a library swallowed) and `LeakRecorder` (checks every request with `check_request`).

### 15.1 MCP server (`tailrd mcp`, stdio only)

Lets an MCP client (Claude Desktop, Claude Code, Cursor, VS Code) drive Tailrd: "tailor my CV for this posting". Stdio only, so there is no open port; local HTTP is a backlog item.

- `mcp_server/service.py`: each tool is a plain function over the services the CLI uses; `server.py` registers them on the MCP SDK 2.x `MCPServer` with annotations (no destructive tools: no wipe, no delete).
- Tools: `profile_summary`, `list_profiles`, `use_profile`, `check_job` (go or no-go, no AI), `analyse_job`, `complete_job`, `answer_gaps`, `preview_payload`, `generate_application` (optional `review`), `rewrite_cover_letter`, `record_sent_answers`, `draft_email` (never sends), `fit_report`, `tracker_list` (50 per page), `tracker_check_companies`, `tracker_due`, `tracker_set_status`, `list_layouts`, `search_jobs` (only when remote-AI job search is enabled). Resources `tailrd://layouts` and `tailrd://applications/{id}/report`; prompt `tailor_for_job`.
- **Tool results go into the host's model context**, so they follow the same allow-list as a payload: `guard_output()` redacts every forbidden value (and phone digits) to "[kept private]" and re-checks. Output folders are relative (file names contain the candidate's name); no PDF bytes are returned.
- Tailrd's own configured provider writes the documents by default, and the host model only orchestrates. With `TAILRD_MCP_WRITER=agent` or `use_writer("agent")` the host writes instead (`llm/agent.py`): `AgentLlmClient` stops the run with `TextNeeded` at the first text it lacks, the tool returns a request id, the host calls `writing_task` and `submit_text` and repeats the tool call, and the run replays with the replies it has. Requests still pass `GuardedLlmClient`, replies pass the same verifier and humanizer. Such runs use the classic engine. Replies live in memory and are dropped when the run ends. MCP sampling is not used, and Tailrd never uses a subscription login.
- Saving an answer to the profile needs the user's consent through elicitation (a `Resolve(...)` dependency returning `Elicit`). A client without elicitation, or a decline, keeps the answer for this job only.
- Errors reach the client as `ToolError` with the plain user message.

### 15.2 RAG over the user's own facts (`tailrd[rag]`)

- **Corpus** (`rag/corpus.py`): fact-ledger entries, latest answered gap questions, past jobs (role, company, job text). **Index** (`rag/index.py`): `<profile>/index.db`, SQLite FTS5 (BM25, unicode61 with diacritics removed) plus embeddings as blobs searched with `sqlite-vec` `vec_distance_cosine`; rows keyed by content hash, so sync is incremental; profile wipe deletes it.
- **Search**: keyword (BM25) always; Ollama embeddings (`/api/embed`, default `bge-m3`, `TAILRD_RAG_EMBED_MODEL`) added automatically when Ollama on loopback has the model (`TAILRD_RAG_EMBEDDER=auto|off`). Otherwise Tailrd quietly stays on keywords and `doctor` shows the `ollama pull` command. Queries drop German and English stopwords. Hits are fused with reciprocal rank fusion (k = 60).
- **Evidence selection** (`rag/evidence.py`): when a budget applies (`TAILRD_RAG_BUDGET_CHARS`, or 0 = automatic: Ollama context x 1.5 characters, no limit for remote providers), the CV and letter writers get a subset of the ledger: every role and degree with its dates and at least one detail per role stay; the least relevant detail lines, projects and interests go. The verifier checks against the full ledger. The report and the run warnings say how many lines were not sent; the preview shows the same subset.
- **Answer reuse** (`rag/similar.py`): a new gap question similar to one answered before (exact key, or similarity at least 0.80 with word overlap at least 0.5) shows "You answered a similar question before" with a "Use this answer" button (web), a hint (CLI) or `similar_answer` (MCP). Never filled in without a click.
- **Similar applications**: review and report pages list earlier applications for similar jobs (title containment and similarity thresholds), "for comparison"; scores do not use them.
- `tailrd rag status|rebuild|eval`; the evaluation set (`src/assets/rag_eval/`, synthetic DE and EN cases) requires recall at least 0.9 for must-have facts.

### 15.3 LangGraph engine (`tailrd[graph]`)

`TAILRD_ENGINE=auto|classic|graph`; `auto` uses LangGraph when installed. The pipeline is split into step functions (`run_setup`, `start_cv`, `cv_repair`, `finish_language`, `review_runs`, `finalize_run`) that the classic loop and the graph nodes both call, so output is the same. LangGraph installs `langchain-core` as a library, but no LangChain model class is used. `tailrd graph` prints both diagrams.

**Application run** (`graph/generation.py`, in memory, compiled with `checkpointer=False`: its state holds PDF bytes and the renderer is in the runtime context, so it is never written to disk, even inside the checkpointed flow):

```mermaid
flowchart TD
    S([start]) --> plan --> write_cv
    write_cv -->|unsupported lines, repairs left| repair_cv
    repair_cv -->|still unsupported| repair_cv
    write_cv -->|clean or limit| finish_language
    repair_cv -->|clean or limit| finish_language
    finish_language -->|next language| write_cv
    finish_language -->|done| review
    review --> finalize --> E([end])
```

`finish_language` renders and fits the CV, writes, checks and renders the letter (the fit loop stays inside the node because it needs the PDF bytes). `review` asks the review panel when the run asked for it. `finalize` scores, saves, mirrors and tracks.

**Job flow** (`graph/flow.py`, checkpointed with `SqliteSaver` in `data/graph.db`, `thread_id = draft_id`; the serializer may restore only the pydantic models reachable from `FlowState`):

```mermaid
flowchart TD
    S([start]) --> load --> ask_questions
    ask_questions -->|interrupt: waiting for answers| choose_options
    choose_options -->|interrupt: waiting for options| generate --> E([end])
```

`JobFlow.start/answer/generate` resume it from any process. It starts from the draft record, so older drafts need no migration. MCP uses it when the graph engine is on; the web and CLI question pages still use `DraftStore` directly.

### 15.4 Review panel (second opinions, never scored)

Three critics read the **finished** CV and letter content (no name, contact data, photo or signature: those are added at render time) and the job posting: *Recruiter* (conventions, structure, first impression), *Hiring manager* (evidence for each must-have), *ATS reviewer* (headings and keyword spelling; the ATS score stays the deterministic one). Prompts: `llm/prompts/review_<critic>.md` plus the shared `review_task.md`.

- Output: `ReviewNote(critic, where, issue, suggestion, rewrite, withheld, severity, replaces, applied)` (`models/review.py`), at most 4 per critic. Proposed wording (`rewrite`) passes `verify_claim` against the whole ledger (job text excuses only names); if it fails, it is withheld and `withheld` carries the verifier's reason. The panel itself never changes a document or a score.
- **Applying a wording** (report page only, `review/apply.py`, `pipeline.apply_review_note`): `replaces` quotes the passage and is kept only if it stands exactly once in the summary, a job or project bullet, or a letter paragraph, as whole sentences. On a click the new wording must raise no new problem in `verify_cv` / `verify_claim` (a bullet against its own sources), the humanizer, the letter rules or the language check; then only that document is rendered again and the run is scored and saved as usual. No AI call.
- Shown as "Second opinions (AI, not scored)" in `analysis.md`, on the report page, in the CLI and as `second_opinions` in the MCP result. A panel failure only adds a warning.
- Chosen per run (web checkbox, `tailrd apply --review/--no-review`, MCP `review`); `TAILRD_REVIEW_PANEL` sets the default. About 3 extra model calls per language.
- **Engines** (`TAILRD_REVIEW_ENGINE=auto|direct|crew`, `auto` = CrewAI when installed): `direct` makes one guarded `complete_json` call per critic. `crew` (`review/crew.py`) runs the same critics as a CrewAI crew: `TailrdCrewLLM` subclasses CrewAI's `BaseLLM` and sends every call through `GuardedLlmClient`; telemetry, tracing and tracking are forced off (`OTEL_SDK_DISABLED`, `CREWAI_DISABLE_TELEMETRY`, `CREWAI_DISABLE_TRACKING`, `CREWAI_TRACING_ENABLED=false`) before CrewAI is imported; agents have no tools, delegation or memory; CrewAI's on-disk task-output store is cleared after every run.
- **Install**: `[crew]` installs together with `[mcp]`, `[rag]` and `[graph]` since `crewai` 1.15.56 (older releases needed `mcp<2` and `pydantic<2.13`). CrewAI supports Python 3.10 to 3.13; `doctor` says which engine the panel uses and why.

## 16. Open decisions

None open. Decisions and their reasons are logged in `Memory.md`.
