# Tailrd: Design

Status: Draft v1 (2026-11-07). Contrast ratios below are approximate; Task P7-04 verifies every pair with a script and records the result here.

## 1. Design principles

1. **Calm and clear.** Job hunting is stressful. Few colours, generous space, one primary action per screen.
2. **Honest.** Say what is sent, what is estimated, and what is missing. No dark patterns, no inflated scores.
3. **You are in control.** Preview before send, confirm before overwrite, toggle per application.
4. **Content first.** The documents are the product; the UI frames them.
5. **Keyboard and screen-reader friendly** by default (semantic HTML first, ARIA only where needed).
6. **Same tokens everywhere.** UI and PDF layouts share the type scale logic and a restrained palette.

## 2. Colour tokens

Defined as CSS variables, switched by `data-theme="light|dark"`; default follows `prefers-color-scheme`, user choice stored in `localStorage`.

| Token | Light | Dark | Use |
|-------|-------|------|-----|
| `--bg` | `#F7F6F3` | `#12161B` | page background |
| `--surface` | `#FFFFFF` | `#1A2027` | cards, inputs |
| `--surface-2` | `#EFEDE8` | `#222A33` | subtle panels, table stripes |
| `--text` | `#1B1F24` | `#E8EAED` | body text |
| `--text-muted` | `#5A6270` | `#A3ABB6` | secondary text |
| `--primary` | `#0F6E6E` | `#5FC2C2` | buttons, links, focus accents |
| `--on-primary` | `#FFFFFF` | `#0B1114` | text on primary |
| `--border` | `#D9D6CE` | `#2E3742` | decorative dividers |
| `--border-strong` | `#8A8F98` | `#7B8490` | input and control boundaries (3:1 or better) |
| `--success` | `#1B7F3B` | `#5FCB84` | matched, saved, Strong Yes |
| `--warning` | `#8A5A00` | `#E5B14A` | Maybe, caution |
| `--danger` | `#B3261E` | `#FF8A80` | errors, No, destructive |
| `--focus` | `#0F6E6E` | `#5FC2C2` | 2 px outline plus 2 px offset |

Approximate contrast on `--surface`/`--bg`: text 15:1+ (light), 14:1+ (dark); muted about 5.7:1 / 7.7:1; primary about 6:1 / 8.6:1; success about 5:1; warning about 5.9:1; danger about 6.5:1. All at least 4.5:1 for text. Status is never conveyed by colour alone: always an icon and a word.

Score colours: 0-39 danger, 40-59 warning, 60-79 primary, 80-100 success, each with a text label.

## 3. Typography

| Use | Font | Fallback |
|-----|------|----------|
| UI | Inter (variable, vendored) | system-ui, Segoe UI, sans-serif |
| Documents (default) | Source Sans 3 (OFL, embedded) | Arial |
| Mono (payload preview, diffs) | ui-monospace stack | Consolas |

UI scale (rem, base 16 px): xs 0.75 / sm 0.875 / base 1 / lg 1.125 / xl 1.25 / 2xl 1.5 / 3xl 1.875 / 4xl 2.25. Body line-height 1.5, headings 1.25. Weights 400, 500, 600. Maximum line length 70 characters for reading text. German strings run longer: never fix button widths; allow wrapping.

## 4. Theme

Light and dark, auto plus manual toggle in the header. Print and PDF output never use the dark theme. Reduced motion respected (`prefers-reduced-motion`): no transitions beyond 150 ms opacity and none when reduced.

## 5. Spacing and layout scale

4 px base: `0, 4, 8, 12, 16, 24, 32, 48, 64` (Tailwind `0, 1, 2, 3, 4, 6, 8, 12, 16`). Radius: 6 px controls, 10 px cards. Shadows minimal (one `sm` for popovers). Max content width 1100 px; wizard column 720 px. Breakpoints 640, 768, 1024.

## 6. UI components

| Component | Notes |
|-----------|-------|
| Button | primary, secondary, ghost, destructive; min height 40 px, target 44 px on touch; visible focus; loading state with spinner and `aria-busy` |
| Input, textarea, select | label always visible above; helper and error text linked with `aria-describedby`; border uses `--border-strong` |
| Toggle (switch) | for photo, signature, personal fields; label includes state text ("Photo: on") |
| Segmented control | language (DE / EN / Both), layout |
| Card | surface with border, used for sections of the profile and report |
| Stepper | wizard: JD, Review, Questions, Options, Generate, Report |
| Question card | one short question, answer input, "Skip", "Save to profile" checkbox (default off) |
| Diff view | side by side before/after, added green and removed red with +/- symbols, mono font |
| File preview | PDF in an `<object>` with download link fallback |
| Score gauge | numeric value large with text label; breakdown as horizontal bars with numbers |
| Badge | status chips with icon and text |
| Toast and inline alert | `role="status"` for info, `role="alert"` for errors |
| Dialog | focus trap, Esc closes, confirm for destructive actions (type "DELETE" for wipe) |
| Crop tool | canvas with fixed 3:4 frame, drag and zoom, keyboard arrows and +/- for accessibility, preview at final size |
| Signature pad | canvas with clear and undo, "Upload PNG instead" path, preview on white |
| Payload preview | collapsible mono block, copy button, provider and local/remote badge |
| Notice banner | privacy and photo notes |

## 7. Layouts (app screens)

- **Shell:** top bar (logo "Tailrd", nav: New application, Profile, Applications, Settings, theme toggle). Single main column. Skip link to main content.
- **Home / New application:** large JD paste area with "or paste a URL" input; primary button "Analyse job". Recent applications below.
- **Wizard:** stepper on top; each step one card; Back and Next at the bottom.
- **Profile:** section cards (Contact, Summary, Experience, Education, Projects, Skills, Certifications, Languages, Links, Extras, Personal and assets). Each field has Edit, Add, Delete. "Wipe profile" in a danger zone at the bottom.
- **Report:** left column: score gauge, breakdown, recommendation, interview chance; right column: documents preview (tabs CV / Letter / DE / EN), file locations; below: next steps checklist and interview prep accordions.
- **Applications (tracker):** table with status badge, date, notes, link to output folder; filters.
- **Settings:** provider, model, local or remote indicator, key status, default layout, language, place, theme, output folder.

On screens below 768 px, columns stack and tables become cards.

## 8. Accessibility (WCAG 2.2 AA)

- Contrast: text 4.5:1, large text and UI boundaries 3:1; verified by script.
- Keyboard: every control reachable and operable; logical tab order; visible focus ring (2 px, 3:1 against adjacent colours); no keyboard traps except dialogs (with Esc).
- Screen readers: landmarks (`header`, `nav`, `main`), one `h1` per page, labels for all inputs, `aria-live` for progress and errors, descriptive link text, `lang` attribute set per page and per language block (`lang="de"` on German previews).
- Targets at least 24 px (aim 44 px), no hover-only content, text resizable to 200%, reflow at 320 px.
- Crop and signature tools have keyboard alternatives and an upload fallback.
- No information by colour alone; icons plus text.
- Motion: respects reduced-motion; no auto-playing animation.
- Generated PDFs: tagged where the renderer supports it, document title and language set, selectable text in logical reading order.
- Automated check: axe (via Playwright) on each page in both themes as part of P7-04.

## 9. Empty, loading, and error states

| State | Pattern |
|-------|---------|
| Empty profile | Illustration-free card: "No profile yet. Upload your CV or paste its text." with two buttons |
| Empty tracker | "No applications yet. Start with a job description." |
| No gaps found | "Your profile covers this job. Nothing to ask." |
| Loading (short) | button spinner plus `aria-busy` |
| Loading (long: generation) | step list with live status ("Extracting job data", "Writing CV (EN)", "Checking facts", "Rendering PDF"), cancel button, no fake percent |
| LLM error | alert: plain-language cause, "Retry" and "Switch provider" actions, details expandable |
| Parse error | "We could not read text from this PDF. It may be a scan. Paste the text instead." |
| Verification stop | list of unsupported claims, each with "Keep it, I confirm", "Remove", or "Edit" |
| Fit error | "Content is longer than 1 page. We can drop: <items>. Choose." |
| Success | toast plus file paths with copy buttons |

Error copy: what happened, why in plain words, what to do next; no stack traces in the UI.

## 10. Document design: shared rules

- Page: A4 (210 x 297 mm). Fonts embedded: Source Sans 3 default. Text colour black-ish `#111111`; accent colour only on name and section rules in the DE and EN layouts (`#0F4C4C`, contrast above 9:1); ATS-Safe is pure black on white.
- Body 10 pt (min 9 pt for fitting), line-height 1.3; section headings 11 pt semi-bold, small caps off, spacing 6 pt above and 3 pt below; item spacing 4 pt; bullets use a standard hyphen or round bullet glyph from the embedded font (text, not an image).
- Dates: language formatters only (DE `MM/JJJJ`, EN `Mon YYYY`).
- No text inside images; the only images are photo and signature.

## 11. CV layout 1: "Lebenslauf (DE)" (`lebenslauf_de`)

- Margins: top 18, right 18, bottom 18, left 20 mm.
- **Header block:** left: name 20 pt semi-bold, below it contact lines (address, phone, email, links) 9.5 pt, stacked. Right: photo 35 x 45 mm at the top-right of the page content area, aligned with the top margin. Header height 45 mm (equal to the photo); without a photo the name block spans the full width and height shrinks.
- **Body grid:** two columns. Left date column 34 mm (dates left-aligned, muted colour `#444444`), gutter 6 mm, right content column fills the rest. Tabular, reverse-chronological. (The tabular grid is real table markup only in this layout, with header-less semantic rows, so text order stays date then content.)
- **Sections in order:** Persönliche Daten (optional, label-value rows, only user-approved fields), Berufserfahrung, Ausbildung, Kenntnisse (label column plus comma-separated skills), Sprachen (language and level), Interessen (optional).
- Each experience entry: date range in the left column; right: job title bold, company and location on the next line, then 2-4 bullets.
- **Footer of last page:** place and date ("München, 07.11.2026"), 12 mm space, signature image (max 45 x 15 mm) with the typed full name below. Signature only when toggled on.
- Page target 1; 2 for senior roles (page 2 repeats nothing except a small running line with name and page number, text only).

## 12. CV layout 2: "International (EN)" (`international_en`)

- Margins 18 mm all round. Single column.
- Header: name 22 pt, one line of contact details separated by a middle dot, links on the same line when they fit. Photo off by default; if on, 30 x 40 mm at the right of the header (still 3:4).
- Sections: Summary (2-3 lines, optional), Experience, Education, Skills, Projects, Certifications, Languages. Heading 11 pt with a 0.5 pt rule below.
- Experience entry: title and date range on one line (title left, date right-aligned via flex, not a table), company and location below, 2-4 bullets with action verbs and the user's own metrics.
- Skills as grouped inline lists ("Languages: ...; Tools: ..."). Signature not shown. No place and date line.

## 13. CV layout 3: "ATS-Safe" (`ats_safe`)

- Margins 20 mm. Single column, no tables, no multi-column, no text boxes, no icons, no images, no signature, no photo, no colour (black on white), no header/footer content.
- Font Source Sans 3 or Arial at 10.5 pt, line-height 1.3.
- Order: name, contact line, Summary, Experience, Education, Skills, Languages, Projects, Certifications (language-specific headings).
- Entry: `Job title, Company, Location` then `Mar 2022 - Present` (or `03/2022 - heute`), then plain hyphen bullets.
- Plain-text-like structure is validated by tests (reading order equals visual order; no images).

## 14. Cover letter layout (`din5008_de`, `standard_en`)

DIN 5008 Form B inspired for DE (not claimed as certified). A4, margins left 25, right 20, top 20, bottom 20 mm. Body 11 pt, line-height 1.3, paragraph spacing 8 pt, no indentation. Full-width letter fits one page.

| Element | DE position and style | EN differences |
|---------|-----------------------|----------------|
| Sender block | Top left in the header zone (above 45 mm): name semi-bold, address, phone, email; 9.5 pt | Same, aligned left; may go top right if the template chooses |
| Recipient block | Address field starting 45 mm from the top, 85 mm wide, 45 mm high: company, contact person (if known), street and city if known | Same position for consistency |
| Place and date | Top right, aligned at 125 mm from the left edge (info block column), on the line of the address field top: "München, 07.11.2026" | "Munich, 7 November 2026", right-aligned |
| Subject line | About 98.5 mm from the top, bold, no "Betreff" label: "Bewerbung als Data Analyst (Kennziffer 4711)" | "Application for Data Analyst (Ref. 4711)" |
| Salutation | One blank line after subject: "Sehr geehrte Damen und Herren," or with the contact person | "Dear Hiring Team," or "Dear First Last," |
| Body | 3-4 paragraphs: hook, evidence 1, evidence 2, confident close; 250-350 words; prose only | Same |
| Closing | "Mit freundlichen Grüßen" followed by the signature image (max 45 x 15 mm, 8 mm space above) then typed full name | "Kind regards", signature, typed name |
| Optional lines | After the name: "Anlagen: Lebenslauf, Zeugnisse"; earliest start or notice period line may appear in the closing paragraph text or as "Eintrittstermin: ..." | "Enclosures: ..." |
| Fold and punch marks | Vector marks at 105 and 210 mm and punch mark at 148.5 mm, 5 mm long, left edge; optional via manifest, default on in DE, off in EN; not images | off |

Signature image appears only when the toggle is on and is never in ATS-oriented documents (the letter has a separate toggle, "per-document" per the brief).

Typography check: letter text is a single flow of paragraphs; no lists; no tables except none. Everything is selectable text.

## 15. Content design (voice)

Plain, specific, active; vary sentence length; lead with evidence. Avoid filler and clichés (list in the humanizer files). Use "Sie" in DE letters (formal), never the informal "du".

## Measured accessibility (P7-04)

Checked on 2026-11-10 by `tests/unit/test_contrast.py` (WCAG contrast of every token pair) and `tests/integration/test_a11y.py` (axe-core in Chromium on the main pages, light and dark, no serious or critical findings).

| Pair | Light | Dark |
|------|-------|------|
| text on background | 15.32 | 15.07 |
| text on surface | 16.56 | 13.61 |
| muted text on background | 5.69 | 7.83 |
| muted text on surface 2 (lowest) | 5.25 | 6.26 |
| link/primary on background | 5.59 | 8.63 |
| button text on primary | 6.04 | 9.04 |
| success on background (lowest light) | 4.69 | 8.96 |
| warning on surface | 5.93 | 8.38 |
| danger on surface | 6.54 | 7.19 |
| strong border on background (needs 3.0) | 3.01 | 4.80 |
| focus ring on surface | 6.04 | 7.80 |

All text pairs are at least 4.5:1; borders and focus rings at least 3:1.
