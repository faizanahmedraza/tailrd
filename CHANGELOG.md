# Changelog

## 0.1.0 (unreleased)

First version.

- Profile: import from PDF, DOCX or text (rules plus optional AI with grounding), review and edit, photo (crop, EXIF removal) and signature (upload or draw).
- Jobs: paste text or link (SSRF-guarded), extraction with injection scan, gap questions, duplicate check, DE and EN detection.
- Documents: tailored CV (three layouts, each in German or English) and cover letter (DIN 5008 style and standard English) as tagged PDFs, with fact verification, humanizer, page fitting and upload-ready file names.
- Analysis: ATS score with breakdown, apply recommendation with blockers, interview-chance estimate, next steps and interview prep.
- Interfaces: web UI (profile, new job, options with payload preview, report, applications, settings, light and dark theme) and CLI (`profile`, `job analyse`, `apply`, `demo`, `tracker`, `serve`, `doctor`).
- Providers: Gemini, OpenAI, Anthropic, Ollama; a privacy guard blocks personal data in model requests.
- Extras: editable Word export, two more CV layouts (modern two-column, compact academic), CV comparison between applications, follow-up reminders and CSV export in the tracker, Ollama health check and model picker, optional local OCR for scanned CVs, accessibility scan with axe.
