# Tailrd: Product Requirements Document

Tagline: **Your application, fitted to every job.**

Status: Draft v1 (2026-11-07). Owner: product/engineering. Keep in sync with `Tasks.md` and `Memory.md`.

## 1. Overview

Tailrd is a local-first application that turns one master profile plus one job description (JD) into:

1. a tailored, human-sounding CV/resume (PDF),
2. a tailored cover letter (PDF),
3. a job-fit analysis (ATS score, apply recommendation, interview-chance estimate, next steps, interview prep).

The user's profile is stored on their own machine and reused for every job. The only data that ever leaves the machine is the text sent to the chosen LLM provider, and the app shows exactly what that is before sending. Photo and signature are never sent.

## 2. Problem statement

Applying well means rewriting the CV and cover letter for every job, matching keywords, and following local conventions (German Lebenslauf vs. international CV, DIN 5008 letters, photo or no photo). This takes 1-2 hours per application, so people either send a generic CV (low hit rate) or burn out.

Generic AI tools make it worse in three ways:

- they invent experience, tools, and metrics;
- they write in a recognisable AI voice ("I am writing to express my interest...");
- they ignore format rules (umlauts, date formats, ATS-safe text, German layout).

Tailrd solves tailoring without fabricating facts, in a human voice, in the right language and layout, and with an honest assessment of whether the job is worth applying to.

## 3. Goals

| ID | Goal |
|----|------|
| G1 | From JD to two PDFs and a report in under 3 minutes of user time (including follow-up questions). |
| G2 | Zero fabricated facts. Every claim in generated text traces to the profile or a user-confirmed answer. |
| G3 | Local-first, privacy-first. Data on disk in readable files; the LLM payload is minimal, previewable, and never contains photo or signature. |
| G4 | Correct DE/EN output: headings, date formats, closing formulas, umlauts, DIN 5008-inspired letter. |
| G5 | ATS-safe by construction: selectable text, standard headings, consistent dates; a strict layout with no images. |
| G6 | Honest guidance: transparent, explainable scoring with clear "estimate" labelling. |
| G7 | Extensible layouts: adding a template requires no code change. |

## 4. Non-goals

- Not an auto-apply bot; it never submits applications.
- Not a job board or listing host: Tailrd does not store or republish job listings. An optional remote-AI job search helper can look up live postings from saved preferences and verify links before handing them off to the tailoring flow.
- No cloud accounts, sync, or multi-user features in the MVP.
- No AI-generated photos or signatures, ever.
- No guarantee of ATS pass or interview outcome; scores are estimates.
- No LinkedIn scraping or profile import in the MVP.
- No languages other than DE and EN in the MVP.

## 5. Target users

| Segment | Needs | Tailrd value |
|---------|-------|--------------|
| Students | Little experience, projects and coursework matter, unsure about conventions | Project-first ordering, guided gap questions, DE/EN conventions handled |
| Graduates | First job, many similar applications | Fast tailoring per JD, honest fit score |
| Career changers | Transferable skills, risk of weak keyword match | Gap questions to surface real adjacent experience, honest "gaps to address" prep |
| High-volume applicants | 10-50 applications, must stay consistent and quick | One profile, upload-ready root copies, tracker, duplicate-JD check |

## 6. Core features

Letters map to the product brief.

**A. Profile Store.** Upload CV (PDF, DOCX, TXT) or paste text; parse into a structured profile (contact, summary, experience, education, projects, skills, certifications, languages, links, extras). Stored in `data/profile/profile.json` with the raw upload kept in `data/profile/source/`. View, edit, add, delete single fields, or wipe, from UI and CLI. Diff and confirm before overwrite. Answers log for reuse. Optional personal fields (photo, signature, birth date and place, nationality, marital status) are excluded from the CV by default.

**B. JD Intake.** Pasted text or URL. Extracts company, role, job ID (or generated slug), location, seniority, must-have and nice-to-have skills, keywords, responsibilities, contact person, and JD language.

**C. Gap detection and questions.** Compares JD requirements with the profile and asks short, specific questions in one batch. Never invents facts. Answers saved with consent. "Skip" is recorded as a known gap. Personal-data fields in a CV always require an explicit ask.

**D. Tailored CV and cover letter.** Rewrite and reorder per JD, truthful keyword mirroring, relevant experience first, quantified achievements only where the user supplied numbers, 1 page (2 for senior). Cover letter 250-350 words with a specific hook, two evidence paragraphs, a confident close, real company and role named. Human-voice rules plus a humanizer pass. ATS rules enforced.

**E. Language and layout system.**
- E1 Language: auto-detect DE/EN, override per application (DE, EN, both).
- E2 Layouts: "Lebenslauf (DE)", "International (EN)", "ATS-Safe"; templates live in `src/templates/`.
- E3 Photo: upload once, 3:4 crop, size limit, about 3.5 x 4.5 cm, per-application toggle.
- E4 Signature: upload transparent PNG or draw; auto background removal and trim; local only.
- E5 Place and date line, per language format, overridable.
- E6 DIN 5008-inspired cover letter.
- E7 Embedded fonts with full German character support.

**F. Outputs.** One folder per application under its company (`<Role>_<JobID>`, just `<Role>` without a job id), rewritten by every run, plus upload-ready copies in `output/` root. `_DE`/`_EN` suffixes when both languages are chosen. Sanitised names; idempotent runs.

**G. Analysis report.** ATS score with breakdown, matched and missing keywords, apply recommendation with reasons, interview-chance estimate, next-steps checklist, interview prep bullets. Shown in UI, saved as `analysis.md`.

## 7. Additional features (post-MVP backlog)

Application tracker (status, dates, notes), more templates, DOCX export, version diff between generated CVs, duplicate-JD check, offline mode with a local LLM (Ollama). The tracker and duplicate-JD check are planned for the MVP because they are cheap and support high-volume users; the rest follow.

## 8. User flow (summary)

1. First run: import CV, review parsed profile, confirm, optionally add photo and signature.
2. New application: paste JD or URL.
3. Review extracted JD data and detected language; choose language, layout, photo/signature toggles, place and date.
4. Answer one batch of gap questions (or skip); choose which answers to save.
5. Preview the exact LLM payload; generate.
6. Review the report; download PDFs; files are already written to `output/`.

## 9. Success metrics

| Metric | Target |
|--------|--------|
| JD to PDFs, user time | median under 3 min |
| Fabrication check | 0 unsupported numbers/entities in final documents across the test corpus (enforced by the verifier) |
| Profile parse field accuracy on fixture CVs | at least 90% of contact, experience, education, skills fields correct |
| Text extractability of every generated PDF (incl. photo and signature on) | 100% |
| ATS-Safe layout image count | 0 |
| Cover letter constraints (250-350 words, no bullets, no banned phrases) | 100% pass |
| Humanizer: banned-phrase hits in final output | 0 |
| Same run inputs produce identical file names and consistent content layout | 100% |
| User-reported: "sounds like me" (qualitative, 5-point) | average 4 or higher |

## 10. Risks and mitigations

| Risk | Impact | Mitigation |
|------|--------|-----------|
| LLM hallucinates facts | Trust-destroying | Fact ledger prompt, verifier pass that checks numbers/entities/dates against profile and answers, reject and retry, show unresolved items as questions |
| CV parsing errors (odd PDFs, columns, scans) | Wrong profile | Review and diff screen before save; clear error for image-only PDFs (no OCR in MVP); manual edit everywhere |
| JD contains prompt-injection text | Manipulated output | JD treated as untrusted data in delimited block, schema-constrained outputs, verifier, no tool execution |
| URL fetch abuse (SSRF) | Local network exposure | http/https only, block private/loopback ranges after DNS resolution, size and time limits, re-check on redirects |
| PDF renderer dependency pain on Windows | Setup failure | Renderer behind an interface; Chromium via Playwright as default, WeasyPrint as alternative; documented setup and a `tailrd doctor` check |
| Page overflow with long profiles | Broken layouts | Deterministic fit loop: drop lowest-relevance items, then reduce font within limits |
| Privacy leakage through logs | Data exposure | Redacting logger, no profile content in logs by default |
| Scores perceived as promises | Misleading | Estimates clearly labelled, factors explained, ranges rather than points |
| Photo bias or cultural mismatch | Harm, rejection | Per-application toggle, defaults by layout, in-UI note that a photo is optional in Germany |
| LLM provider outage or rate limit | Blocked run | Retry with backoff, clear error, local LLM option |
