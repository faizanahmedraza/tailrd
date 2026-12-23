# Tailrd: Design

Status: v3 (2026-12-14), one sheet with rows that open. Contrast ratios are measured by a script; see the end of this file.

## 1. Design principles

1. **Calm and clear.** Job hunting is stressful. Few colours, generous space, one primary action per screen.
2. **Honest.** Say what is sent, what is estimated, and what is missing. No dark patterns, no inflated scores.
3. **You are in control.** Preview before send, confirm before overwrite, toggle per application.
4. **Content first.** The documents are the product; the UI frames them.
5. **Keyboard and screen-reader friendly** by default (semantic HTML first, ARIA only where needed).
6. **Same tokens everywhere.** UI and PDF layouts share the type scale logic and a restrained palette.

## 2. Colour tokens

Direction: **one sheet, rows that open**. A green head on every page carries the title and what you can do there; everything else lies on a single white sheet, parted by hairlines. Amber is used for one thing only: the key that takes you to the next step (and the current step and menu entry). No cards, no drawn depth: the only 3D is the Home picture, the app's own CV layouts rendered in Blender. Status colours are only for status and always come with an icon and a word.

Defined as CSS variables in `src/web/static/app.css`, switched by `data-theme="light|dark"`; default follows `prefers-color-scheme`, user choice stored in `localStorage`. The first three `:root` blocks are read by `tests/unit/test_contrast.py`, so keep their names and hex values there.

| Token | Light | Dark | Use |
|-------|-------|------|-----|
| `--bg` | `#E4ECE8` | `#0B120F` | the ground around the sheet |
| `--surface` | `#FFFFFF` | `#151E1A` | the sheet, inputs, menus, dialogs, toasts |
| `--surface-2` | `#F0F5F2` | `#1D2823` | code, hovered rows, empty part of a bar |
| `--text` | `#15211C` | `#E6ECE9` | body text |
| `--text-muted` | `#4C5A54` | `#A8B5AF` | current values in rows, hints, table heads |
| `--primary` | `#0F5E49` | `#86D0B3` | links, icons, selected layout, finished steps |
| `--on-primary` | `#FFFFFF` | `#07130E` | text on primary |
| `--border` | `#D6E0DB` | `#313F38` | hairlines between rows |
| `--border-strong` | `#6B7A73` | `#7C8E86` | input and button edges (3:1 or better) |
| `--success` | `#17683A` | `#74D398` | matched, saved, Strong Yes (with a check icon) |
| `--warning` | `#7E4C00` | `#EDBB55` | Maybe, AI not available (with a triangle icon) |
| `--danger` | `#AE231C` | `#FF9288` | errors, No, destructive (with a cross icon) |
| `--focus` | `#0F5E49` | `#F6B93B` | 2 px outline plus 2 px offset (amber on the green head) |

Fixed in both themes: `--field` `#0B5542` and `--field-dark` `#084434` (page head, header), `--key` `#F6B93B` with `--on-key` `#1B1503` (the main button).

Derived tokens (same file, the `:root` block after those three): `--rule`, `--rule-strong`, font stacks, the type and spacing scales below, `--radius: 6px`, `--radius-sheet: 12px`, `--dur: 120ms`. Rules below that block use tokens only, never a colour or a font by name.

Score colours: 0-39 danger, 40-59 warning, 60-79 primary, 80-100 success, shown as the colour of the large number and its bar, always with the number and a text label.

## 3. Typography

| Use | Font | Fallback |
|-----|------|----------|
| UI text | Barlow 400, 500, 600, italic (OFL, woff2 in `src/assets/fonts/ui`) | system-ui, Segoe UI, sans-serif |
| Titles, row names, large numbers | Barlow Semi Condensed 600 | Barlow, sans-serif |
| Payload preview, diffs, paths | IBM Plex Mono 400, 500 | ui-monospace, Consolas |
| Documents (default) | Source Sans 3 (OFL, embedded in PDFs) | Arial |

The UI fonts are served from `/fonts` and never fetched from the internet. Licences: `src/assets/fonts/OFL-Barlow.txt`, `OFL-IBMPlex.txt`.

UI scale (px): 13 / 15 / 17 / 19 / 22 / 28 / 38 (`--fs-xs` to `--fs-2xl`). Body line-height 1.5, headings 1.08 to 1.3. Weights 400, 500, 600. Reading text at most 68 characters. Labels and table heads are sentence case in the body face: no uppercase, no letter spacing, no small label above a title. German strings run longer: never fix button widths; allow wrapping.

## 4. Theme and motion

Light and dark, auto plus a manual choice on the Settings page. Print never uses the dark theme. Motion is functional only, about 120 ms: buttons press 1 px, chevrons turn, toasts leave. Nothing moves on load. Text never fades in: a fade lowers contrast while it runs (axe catches it). Nothing moves under `prefers-reduced-motion`.

## 5. Spacing and layout scale

4 px base: `4, 8, 12, 16, 24, 32, 48, 64` (`--s1` to `--s8`). Radius 6 px on controls, 12 px on the sheet. One shadow for what floats (menu, dialog, toast, the form on Home) and a soft one under the sheet. Max width 1200 px with a 24 px gutter (12 px below 768 px). Rows have a 16 rem name column (`--label-col`). Breakpoints 520, 767, 1024.

## 6. UI components

| Component | Notes |
|-----------|-------|
| Row that opens (`.fold`, macro in `_fold.html`) | the building block of every long page: icon, name, **current value**, chevron. Closed it answers "what is set here?", open it shows the controls. `app.js` keeps the value in step with fields marked `data-echo`, remembers open rows for the tab (`sessionStorage`), and opens a row when a link, the tour or a wrong field points inside it. Give every row an `id` |
| Icons (`_icons.html`) | one family, 20 px, 1.6 stroke, decorative: the name beside it says the same |
| Section (`.card`) | a hairline, a heading, the content. Never a box, never one inside another |
| Page head | title, one sentence, actions; white on the green field. No label above the title |
| Sheet (`.sheet`) | wraps everything after the page head; overlaps the head by 40 px |
| Button | primary (amber, one per screen), secondary (outline), danger (red text), `.quiet` (text only, for actions in table rows); 44 px high, `.sm` 36 px on a mouse and 44 px on touch; while busy the label reads "Working..." with `aria-busy` |
| Small menu (`details.menu`) | rarely used actions behind one button, for example Import or export |
| Icon button | 40 px (44 px on touch), always with `aria-label` and a tooltip (`title`) |
| Input, textarea, select | label above; 44 px high; helper text linked with `aria-describedby`; border `--border-strong`, the focus ring is an outline |
| Badge | a word on a light tint; success, warning and danger add an icon |
| Notice and alert | an icon on a light tint |
| Stepper | four columns with a 4 px bar: green when done (with a check), amber for the current step, grey for what comes |
| Score | the number in 88 px with the recommendation beside it, the text "ATS score: N / 100" and one bar; the four parts are in the row "Score in detail" |
| Tables | muted head over a strong rule, hairlines between rows, tabular figures; below 768 px each row becomes a stacked block with the column name before each value (`data-label`) |
| Disclosure (`details`) | custom chevron, 44 px summary, hairline between items |
| Layout picker | collapsed list; sample pages as paper thumbnails; the chosen one has a green outline and a "Selected" tag |
| Toast | under the header, with an icon, closes by itself (7 to 12 s), pauses on hover or focus |
| Progress | while documents are made: a spinner, the elapsed time, and the real steps the server reports (`GET /jobs/<id>/progress`), never a percentage |
| Empty state (`.empty`) | a one-line statement, one sentence on what to do, and a button when there is a next step |
| First-run steps (`.slip-steps`) | on Home while there is no profile: three numbered steps (profile, job, documents) with Set up profile as the main button. With a profile, the row "How it works" shows the four steps, open until the first application exists |
| Compact list (`.compact-table`) | skills, languages, links, certifications and interests on the profile: one row per entry with its fields as columns; on a phone one line per entry, empty fields hidden |
| Sticky bar | the main button of long forms (Options, questions, import review, Add) stays at the bottom of the screen (`.sticky-actions`) |
| Drop zone (`_dropzone.html`) | dashed area for CV, JSON, photo and signature uploads; the real file input covers it, so clicking and dropping both work; the chosen file name is shown |
| Confirm dialog | delete and discard ask in a `<dialog>` in the app's style (Cancel has the focus; Esc or a click outside cancels), never the browser popup |
| Profile switch dialog (`_switch_choice.html`) | choosing a profile in the header opens a `<dialog>` at once with the two ways to switch; the one in use has the focus, Cancel, Esc or a click outside restores the picker. The new page fades in (no fade with reduced motion). `/profiles/switch` shows the same choice as a page for new and copied profiles |
| Search picker (`data-choices`) | for choosing one of many applications: only a search box until 2 characters or a `#number` are typed, then a list of buttons as tall as its matches (about 6 rows at most, then it scrolls); not a `<select>`, which phones draw as a closed box. Picking one puts its name in the box and closes the list; editing the text clears the choice |
| Guided tour (`tour.js`) | thirteen steps over Home, Profile, New job, Answers, Roles, Applications and Settings. Started from "Take the tour" (first-run steps, footer). The part being explained is highlighted (a closed row is opened first) and the rest dimmed; a card shows "Step N of 13", Back, Next and Skip. Esc ends it, arrow keys move, focus stays in the card. Targets are marked with `data-tour` attributes, so moving an element does not break the tour |

## 7. Layouts (app screens)

- **Shell:** dark green header with brand, menu (Home, Apply, Profile, Settings) and the AI model in use; the active entry has an amber rule. Footer: one sentence on where data stays, and the tour. Skip link to main content.
- **Home:** one box for a job ad or a link to it, beside the app's own CV layouts. Below, what waits for you (reminders and drafts side by side), the five latest applications that were sent, and three lines on what the app works with (profile, AI model with the reason when it is not available, applications).
- **Wizard:** stepper on top. Step 2 shows the facts of the job, then the questions; step 3 is seven rows whose defaults fit most jobs, so it can be left with one press.
- **Profile:** name and contact, a search box, then one row per section with its entries in the closed row; below, managing profiles, import and backup.
- **Report:** how well you fit beside the files, the preview, then rows for missing keywords, score in detail, interview chance and keyword match, form questions, next steps and preparation.
- **Applications:** reminders and drafts as rows, search, the table with expandable rows, and comparing two CVs as a row.
- **Settings:** one row per topic with its current value, saved together at the bottom; below, what belongs to this browser and this installation.

On screens below 1024 px the report columns stack and the Home picture moves above the form; below 768 px tables become stacked rows, a row's value moves under its name, and the menu is a line of its own.

### The Home picture

`src/web/static/art/home.webp` shows real output: `scripts/ui_art/sheets.py` exports three CV layouts and a letter with made-up data, `scripts/ui_art/hero.py` renders them as paper in Blender (5.2, Cycles). Run both again when a layout changes its look, then save the result as WebP (3200 x 1340).

## 8. Accessibility (WCAG 2.2 AA)

- Contrast: text 4.5:1, large text and UI boundaries 3:1; verified by script.
- Keyboard: every control reachable and operable; logical tab order; visible focus ring (2 px, 3:1 against adjacent colours); no keyboard traps except dialogs (with Esc).
- Screen readers: landmarks (`header`, `nav`, `main`), one `h1` per page, labels for all inputs, `aria-live` for progress and errors, descriptive link text, `lang` attribute set per page and per language block (`lang="de"` on German previews).
- Targets 44 px for buttons, inputs and nav links (small buttons and icon buttons 36 to 40 px with a mouse, 44 px on touch), no hover-only content, text resizable to 200%, reflow at 320 px.
- Crop and signature tools have keyboard alternatives and an upload fallback.
- No information by colour alone; icons plus text.
- Motion: respects reduced-motion; no auto-playing animation.
- Generated PDFs: tagged where the renderer supports it, document title and language set, selectable text in logical reading order.
- Automated check: axe (via Playwright) on each page in both themes as part of P7-04.

## 9. Empty, loading, and error states

| State | Pattern |
|-------|---------|
| Empty profile | "No profile yet" with the import form right below; Home shows Set up profile and Take the tour |
| Empty tracker | "No applications yet." with one sentence and a New application button; a filtered list with no match says so and offers to clear the filters |
| No gaps found | "Your profile covers this job. Nothing to ask." with Continue to options |
| AI not available | Home, New job, import and Options say which problem it is (Ollama not installed, not running, model missing, no key), give the exact fix, leave the AI choice unticked, and say that Tailrd still works without AI |
| Loading (short) | button spinner plus `aria-busy` |
| Loading (long: generation) | spinner, elapsed time and the real steps the pipeline reports ("Writing CV", "Rendering CV", "Writing cover letter", ..., "Saving files"), polled from `GET /jobs/<id>/progress`; no percentage. Tailrd stops waiting after 15 minutes and says so |
| Any error (AI, parse, verification, fit) | error page with the plain-language message, "Try again" (sends the very same request once more, files included; shown only when the page came from a form), "Back to change something" and "Switch AI model". The message itself names the cause: a scanned PDF, the claims that could not be backed by your facts, or what to shorten when the CV does not fit on one page |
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

Checked on 2026-12-14 by `tests/unit/test_contrast.py` (WCAG contrast of every token pair) and `tests/integration/test_a11y.py` (axe-core in Chromium on the main pages, light and dark, no serious or critical findings). Screenshots at 320, 768 and 1280 px in both themes showed no sideways scrolling.

| Pair | Light | Dark |
|------|-------|------|
| text on background | 15.39 | 15.09 |
| text on surface | 17.06 | 14.08 |
| muted text on background | 5.98 | 7.94 |
| muted text on surface 2 (lowest) | 5.47 | 6.43 |
| link/primary on background | 5.45 | 8.63 |
| button text on primary | 6.04 | 9.04 |
| success on background (lowest light) | 4.87 | 8.96 |
| warning on surface | 5.93 | 8.65 |
| danger on surface | 6.54 | 7.43 |
| strong border on background (needs 3.0) | 3.34 | 4.80 |
| focus ring on surface | 6.04 | 8.06 |

All text pairs are at least 4.5:1; borders and focus rings at least 3:1.
