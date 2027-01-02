"""One application run: write, check, render and save the documents for each chosen language."""

from __future__ import annotations

from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from pathlib import Path
from typing import Literal

from tailrd.config import Settings
from tailrd.errors import ProfileValidationError, RenderError, VerificationError
from tailrd.generate.cv_writer import (
    CvResult,
    CvRun,
    cv_finish,
    cv_needs_repair,
    cv_repair,
    cv_start,
    write_cv,
)
from tailrd.generate.fitter import SPILL_LINES, FitResult, drop_one, fill_page, fit_pages
from tailrd.generate.letter_writer import LetterResult, write_letter
from tailrd.jd.drafts import DraftStore
from tailrd.jd.dupes import jd_hash
from tailrd.lang.detect import detect_language
from tailrd.llm.base import LlmClient
from tailrd.llm.payload import GuardedLlmClient, build_ledger
from tailrd.models.analysis import Analysis
from tailrd.models.application import Application
from tailrd.models.documents import (
    ApplicationOptions,
    CvContent,
    DocumentRef,
    Lang,
    LetterContent,
    RunSummary,
)
from tailrd.models.jd import JobDescription
from tailrd.models.profile import Profile
from tailrd.models.review import ReviewNote
from tailrd.output.mirror import resolve_run_dir, sync_and_clean_output
from tailrd.output.writer import (
    DocFile,
    WrittenFiles,
    letter_needs_edit,
    write_letters,
    write_outputs,
)
from tailrd.profile.registry import ProfileRegistry
from tailrd.profile.store import ProfileStore
from tailrd.rag.evidence import EvidenceSelector, make_selector
from tailrd.render.chromium import ChromiumRenderer
from tailrd.render.context import Assets, cv_context, letter_context
from tailrd.render.docx_export import cv_to_docx, letter_to_docx
from tailrd.render.engine import Layout, TemplateRegistry, render_html
from tailrd.render.manifest import Manifest
from tailrd.render.pdf import PdfRenderer, PdfReport, analyse_pdf, check_pdf
from tailrd.review.apply import apply_wording, swap_wording
from tailrd.review.panel import PanelResult, ReviewInput, run_panel
from tailrd.review.panel import render_markdown as review_markdown
from tailrd.scoring.report import ReportInput, build_analysis, render_markdown
from tailrd.tracker.replies import PastResults, past_results
from tailrd.tracker.repo import TrackerRepo
from tailrd.tracker.shared import check_may_apply, job_of

DEFAULT_CV_LAYOUT = {"de": "lebenslauf_de", "en": "international_en"}
DEFAULT_LETTER_LAYOUT = {"de": "din5008_de", "en": "standard_en"}
MAX_PAGES = 99  # no page limit for a CV unless the user asks for one page

RendererFactory = Callable[[], AbstractContextManager[PdfRenderer]]


def font_range(manifest: Manifest, chosen: float | None) -> tuple[float, float]:
    """Start size and the smallest size the fit loop may use. A chosen size is the user's call."""
    start = chosen or manifest.font.size_pt
    return start, min(manifest.font.min_size_pt, start)


def languages_of(choice: str) -> list[Lang]:
    return ["de", "en"] if choice == "both" else [choice]  # type: ignore[list-item]


def cv_layout_for(registry: TemplateRegistry, chosen: str, lang: Lang) -> Layout:
    """The chosen layout if it supports the language, otherwise the closest match for that language.

    The standard pair (Lebenslauf for German, International for English) follows the language,
    so a bilingual run never puts the English CV in the German layout or the reverse.
    """
    if chosen in DEFAULT_CV_LAYOUT.values():
        chosen = DEFAULT_CV_LAYOUT[lang]
    layout = registry.get("cv", chosen)
    if lang in layout.manifest.languages:
        return layout
    same_kind = [
        m
        for m in registry.list("cv")
        if lang in m.languages and m.ats_safe == layout.manifest.ats_safe
    ]
    pick = (
        DEFAULT_CV_LAYOUT[lang]
        if any(m.id == DEFAULT_CV_LAYOUT[lang] for m in same_kind)
        else (same_kind[0].id if same_kind else DEFAULT_CV_LAYOUT[lang])
    )
    return registry.get("cv", pick)


def letter_layout_for(registry: TemplateRegistry, lang: Lang, chosen: str | None = None) -> Layout:
    """The chosen letter layout if it supports the language, otherwise the standard one."""
    if chosen and ("letter", chosen) in registry.layouts:
        layout = registry.get("letter", chosen)
        if lang in layout.manifest.languages:
            return layout
    return registry.get("letter", DEFAULT_LETTER_LAYOUT[lang])


def assets_for(profile: Profile, store: ProfileStore) -> Assets:
    def existing(name: str | None) -> Path | None:
        path = store.assets_dir / name if name else None
        return path if path is not None and path.is_file() else None

    return Assets(existing(profile.personal.photo_file), existing(profile.personal.signature_file))


def default_options(
    profile: Profile, jd: JobDescription, registry: TemplateRegistry, assets: Assets, today: date
) -> ApplicationOptions:
    """Proposed settings for one application. The user can change every one of them."""
    lang: Lang = jd.language
    prefer = profile.preferences.preferred_layout
    chosen = prefer if prefer and ("cv", prefer) in registry.layouts else DEFAULT_CV_LAYOUT[lang]
    layout = cv_layout_for(registry, chosen, lang)
    m = layout.manifest
    place = profile.preferences.default_place or profile.contact.address.city or ""
    return ApplicationOptions(
        language=lang,
        layout=m.id,
        include_photo=m.photo.supported
        and m.photo.default
        and not jd.no_photo_requested
        and assets.photo is not None,
        include_signature=m.signature.supported
        and m.signature.default
        and assets.signature is not None,
        place=place,
        date=today,
        include_interests=False,
    )


@dataclass
class LanguageRun:
    lang: Lang
    cv: CvResult
    cv_fit: FitResult[CvContent]
    letter: LetterResult | None  # None when only the CV was asked for
    letter_fit: FitResult[LetterContent] | None
    cv_layout: str
    letter_layout: str
    cv_pdf: PdfReport
    manifest: Manifest

    @property
    def letter_needs_edit(self) -> bool:
        return self.letter is not None and self.letter.source == "template"


@dataclass
class RunResult:
    files: WrittenFiles
    runs: list[LanguageRun]
    application: Application
    analyses: dict[Lang, Analysis]
    warnings: list[str] = field(default_factory=list)
    link: Path | None = None
    application_updated: bool = (
        False  # the run replaced the files of an application already tracked
    )
    moment: datetime | None = None  # the run's timestamp; reusing it rewrites the same folder
    reviews: dict[Lang, list[ReviewNote]] = field(default_factory=dict)  # second opinions


def _default_renderer() -> AbstractContextManager[PdfRenderer]:
    return ChromiumRenderer()


@dataclass
class RunSetup:
    """Everything one application run needs. Shared by the classic loop and the graph engine."""

    settings: Settings
    profile: Profile
    jd: JobDescription
    options: ApplicationOptions
    llm: LlmClient | None
    guarded: LlmClient | None
    evidence: EvidenceSelector | None
    registry: TemplateRegistry
    assets: Assets
    moment: datetime
    answers: list[tuple[str, str]] | None
    answer_keys: dict[str, str]
    known_gaps: set[str]
    progress: Callable[[str], None]
    warnings: list[str] = field(default_factory=list)

    def tag(self, lang: Lang) -> str:
        return f" ({lang.upper()})" if self.options.language == "both" else ""


def run_setup(
    settings: Settings,
    profile: Profile,
    jd: JobDescription,
    options: ApplicationOptions,
    llm: LlmClient | None,
    *,
    answers: list[tuple[str, str]] | None = None,
    answer_keys: dict[str, str] | None = None,
    known_gaps: set[str] | None = None,
    registry: TemplateRegistry | None = None,
    now: Callable[[], datetime] = datetime.now,
    on_progress: Callable[[str], None] | None = None,
) -> RunSetup:
    check_may_apply(settings, job_of(jd))
    store = ProfileStore(settings.profile_dir)
    assets = assets_for(profile, store)
    setup = RunSetup(
        settings=settings, profile=profile, jd=jd, options=options, llm=llm,
        guarded=GuardedLlmClient(llm, profile) if llm is not None else None,
        evidence=make_selector(settings, profile, store) if llm is not None else None,
        registry=registry or TemplateRegistry(), assets=assets,
        moment=now().replace(microsecond=0), answers=answers, answer_keys=answer_keys or {},
        known_gaps=known_gaps or set(), progress=on_progress or (lambda _msg: None),
    )  # fmt: skip
    if options.include_photo and assets.photo is None:
        setup.warnings.append("No photo is stored in your profile, so the CV has no photo.")
    if (options.include_signature or options.letter_signature) and assets.signature is None:
        setup.warnings.append(
            "No signature is stored in your profile, so the documents have no signature."
        )
    return setup


def start_cv(setup: RunSetup, lang: Lang) -> CvRun:
    """Progress message, then the first CV draft for one language."""
    setup.progress(f"Writing CV{setup.tag(lang)}")
    o = setup.options
    return cv_start(
        setup.profile, setup.jd, setup.guarded, lang,
        answers=setup.answers, order="chronological",
        include_interests=o.include_interests, today=setup.moment.date(),
        strict=o.cv_mode == "strict",
        include_certifications=o.include_certifications, evidence=setup.evidence,
    )  # fmt: skip


def write_and_fit_letter(
    setup: RunSetup, renderer: PdfRenderer, lang: Lang
) -> tuple[LetterResult, FitResult[LetterContent], Layout]:
    """Write, render and fit the cover letter of one language."""
    options = setup.options
    setup.progress(f"Writing cover letter{setup.tag(lang)}")
    letter = write_letter(
        setup.profile, setup.jd, setup.guarded, lang, answers=setup.answers,
        start_date=options.start_date, include_ref=options.include_generated_ref,
        on_unresolved="trim", evidence=setup.evidence,
    )  # fmt: skip
    return letter, *fit_letter(setup, renderer, lang, letter.letter)


def fit_letter(
    setup: RunSetup, renderer: PdfRenderer, lang: Lang, content: LetterContent
) -> tuple[FitResult[LetterContent], Layout]:
    """Render and fit a written cover letter."""
    options, assets, profile, jd = setup.options, setup.assets, setup.profile, setup.jd
    warnings = setup.warnings
    tag = setup.tag(lang)
    letter_layout = letter_layout_for(setup.registry, lang, options.letter_layout)
    lang_options = options.model_copy(update={"language": lang})
    lm = letter_layout.manifest
    lt_start, lt_min = font_range(lm, options.font_size_pt)

    def render_letter(
        content: LetterContent,
        font_pt: float,
        spacing: float | None = None,
        *,
        _l: Layout = letter_layout,
        _o: ApplicationOptions = lang_options,
    ) -> bytes:
        ctx = letter_context(
            _l, content, profile, jd, _o, assets, font_pt=font_pt, line_spacing=spacing
        )
        return renderer.render(render_html(_l, ctx))

    setup.progress(f"Rendering cover letter{tag}")
    letter_fit = fit_pages(
        render_letter, content, target_pages=1, font_pt=lt_start,
        min_pt=lt_min, allow_overflow=True,
        render_spaced=render_letter, spacing=lang_options.line_spacing,
    )  # fmt: skip
    if letter_fit.pages > 1:
        warnings.append(
            f"{lang.upper()}: the cover letter needs {letter_fit.pages} pages."
            if options.language == "both"
            else f"The cover letter needs {letter_fit.pages} pages."
        )
    use_sig = (
        lang_options.include_signature
        if lang_options.letter_signature is None
        else lang_options.letter_signature
    )
    sig_expected = int(
        bool(
            use_sig
            and lm.signature.supported
            and "signature" in lm.images_allowed
            and assets.signature
        )
    )
    check_pdf(analyse_pdf(letter_fit.pdf), lm, expected_images=sig_expected)
    return letter_fit, letter_layout


def fit_cv(
    setup: RunSetup, renderer: PdfRenderer, lang: Lang, cv: CvContent
) -> tuple[FitResult[CvContent], PdfReport, Manifest]:
    """Render and fit a written CV."""
    options, assets, profile = setup.options, setup.assets, setup.profile
    tag = setup.tag(lang)
    cv_layout = cv_layout_for(setup.registry, options.layout, lang)
    lang_options = options.model_copy(update={"language": lang})

    setup.progress(f"Rendering CV{tag}")
    m = cv_layout.manifest
    cv_start_pt, cv_min = font_range(m, options.font_size_pt)

    def render_cv(
        content: CvContent,
        font_pt: float,
        spacing: float | None = None,
        gap: float = 0.0,
        *,
        _l: Layout = cv_layout,
        _o: ApplicationOptions = lang_options,
    ) -> bytes:
        ctx = cv_context(
            _l, content, profile, _o, assets, font_pt=font_pt, line_spacing=spacing,
            gap_extra=gap,
        )  # fmt: skip
        return renderer.render(render_html(_l, ctx))

    if options.cv_one_page:
        cv_fit = fit_pages(
            render_cv, cv, target_pages=1, font_pt=cv_start_pt,
            min_pt=cv_min, drop=drop_one,
            render_spaced=render_cv, spacing=lang_options.line_spacing,
            error_hint=(
                "Shorten your summary or remove older roles and bullets in your profile, "
                "or untick 'Keep the CV on one page' to let it run longer."
            ),
        )  # fmt: skip
    else:
        cv_fit = fit_pages(
            render_cv, cv, target_pages=MAX_PAGES, font_pt=cv_start_pt,
            min_pt=cv_min,
        )  # fmt: skip
        first = analyse_pdf(cv_fit.pdf)
        if first.pages > 1 and first.last_page_lines <= SPILL_LINES:
            # Only the tail (last lines, date, signature) would sit alone on a new page.
            cv_fit = fit_pages(
                render_cv, cv, target_pages=first.pages - 1, font_pt=cv_start_pt,
                min_pt=cv_min, allow_overflow=True, drop=drop_one,
                render_spaced=render_cv, spacing=lang_options.line_spacing,
            )  # fmt: skip
    cv_fit = fill_page(
        render_cv, cv_fit, spacing=lang_options.line_spacing,
        max_font_pt=cv_start_pt if options.font_size_pt else min(cv_start_pt + 1.0, 12.0),
    )  # fmt: skip
    expected = int(
        bool(
            lang_options.include_photo
            and m.photo.supported
            and "photo" in m.images_allowed
            and assets.photo
        )
    )
    expected += int(
        bool(
            lang_options.include_signature
            and m.signature.supported
            and "signature" in m.images_allowed
            and assets.signature
        )
    )
    cv_report = analyse_pdf(cv_fit.pdf)
    check_pdf(cv_report, m, expected_images=expected)
    return cv_fit, cv_report, m


def _dropped_note(lang: Lang, fit: FitResult[CvContent]) -> list[str]:
    if not fit.dropped:
        return []
    return [f"{lang.upper()}: to fit the page, removed: {', '.join(fit.dropped)}."]


def finish_language(
    setup: RunSetup, renderer: PdfRenderer, lang: Lang, cv: CvResult
) -> LanguageRun:
    """Render and fit the CV, write and render the letter, collect the warnings."""
    options, warnings = setup.options, setup.warnings
    letter_layout = letter_layout_for(setup.registry, lang, options.letter_layout)
    cv_fit, cv_report, m = fit_cv(setup, renderer, lang, cv.cv)
    letter: LetterResult | None = None
    letter_fit: FitResult[LetterContent] | None = None
    if options.include_letter:
        letter, letter_fit, _ = write_and_fit_letter(setup, renderer, lang)

    run = LanguageRun(
        lang, cv, cv_fit, letter, letter_fit, m.id, letter_layout.manifest.id, cv_report, m
    )
    for w in (*cv.warnings, *(letter.warnings if letter else [])):
        warnings.append(f"{lang.upper()}: {w}" if options.language == "both" else w)
    warnings.extend(_dropped_note(lang, cv_fit))
    return run


def review_runs(setup: RunSetup, runs: list[LanguageRun]) -> PanelResult | None:
    """Second opinions on the finished documents, or None when the panel was not asked for.

    Runs on the final content only; it changes no document and no score."""
    if not setup.options.review_panel:
        return None
    inputs = [
        ReviewInput(
            r.lang, r.cv_fit.content, r.letter_fit.content if r.letter_fit else None,
            setup.jd,
        )
        for r in runs
    ]  # fmt: skip
    result = run_panel(
        setup.settings, setup.guarded, build_ledger(setup.profile, setup.answers), inputs,
        setup.progress,
    )  # fmt: skip
    setup.warnings.extend(result.warnings)
    return result


def _letter_file(run: LanguageRun, content: bytes, ext: str = "pdf") -> DocFile:
    return DocFile("letter", run.lang, content, ext, needs_edit=run.letter_needs_edit)


def _cv_version(runs: list[LanguageRun], options: ApplicationOptions) -> str:
    """How this CV was made, to compare which kind gets replies."""
    parts = [f"{r.cv_layout} {r.lang.upper()}" for r in runs]
    parts.append("one page" if options.cv_one_page else "full length")
    if all(r.cv.source == "rules" for r in runs):
        parts.append("own wording")
    return ", ".join(parts)


def _past_results(settings: Settings, jd: JobDescription, today: date) -> PastResults:
    repo = TrackerRepo(settings.data_dir / "tailrd.db")
    return past_results(repo.list_all(), repo.histories(), jd.role_title, today)


def finalize_run(
    setup: RunSetup, runs: list[LanguageRun], review: PanelResult | None = None
) -> RunResult:
    """Score, save the files, mirror them and record the application."""
    settings, profile, jd, options, llm = (
        setup.settings, setup.profile, setup.jd, setup.options, setup.llm,
    )  # fmt: skip
    registry, moment, warnings = setup.registry, setup.moment, setup.warnings
    if not runs:
        raise RenderError("Nothing was generated.")
    setup.progress("Analysing the fit")
    analyses: dict[Lang, Analysis] = {}
    reports: dict[Lang, str] = {}
    past = _past_results(settings, jd, moment.date())
    for r in runs:
        inp = ReportInput(
            profile=profile, jd=jd, lang=r.lang, cv=r.cv_fit.content, pdf=r.cv_pdf, manifest=r.manifest,
            answers=setup.answer_keys, known_gaps=setup.known_gaps, today=moment.date(),
            provider=llm.provider if llm else "none", is_local=llm.is_local if llm else True,
            writer=r.cv.source, replaced=r.cv.replaced,
            warnings=[*r.cv.warnings, *(r.letter.warnings if r.letter else [])],
            changes=r.letter.changes if r.letter else [],
            past=past,
        )  # fmt: skip
        analysis, detail = build_analysis(inp)
        analyses[r.lang] = analysis
        reports[r.lang] = render_markdown(inp, analysis, detail)
        if review is not None and r.lang in review.notes:
            reports[r.lang] += "\n" + review_markdown(review.notes[r.lang])
    setup.progress("Saving files")
    docs = []
    for r in runs:
        docs.append(DocFile("cv", r.lang, r.cv_fit.pdf))
        if r.letter_fit is not None:
            docs.append(_letter_file(r, r.letter_fit.pdf))
        if options.export_docx:
            lang_options = options.model_copy(update={"language": r.lang})
            docs.append(
                DocFile(
                    "cv", r.lang,
                    cv_to_docx(
                        r.cv_fit.content, profile, lang_options, r.manifest, r.cv_fit.font_pt,
                        setup.assets, r.cv_fit.spacing, r.cv_fit.gap_mm,
                    ),
                    "docx",
                )
            )  # fmt: skip
            if r.letter_fit is not None:
                docs.append(
                    _letter_file(
                        r,
                        letter_to_docx(
                            r.letter_fit.content, profile, jd, lang_options,
                            registry.get("letter", r.letter_layout).manifest, r.letter_fit.font_pt,
                            setup.assets, r.letter_fit.spacing,
                        ),
                        "docx",
                    )
                )  # fmt: skip
    synced = sync_and_clean_output(
        settings.link_dir, settings.output_dir, db_path=settings.data_dir / "tailrd.db"
    )
    if synced.warning:
        warnings.append(synced.warning)
    files = write_outputs(
        synced.active_dir / ProfileRegistry(settings.data_dir).output_sub(), company=jd.company, full_name=profile.contact.full_name,
        docs=docs, analyses=reports, jd_text=jd.raw_text, role=jd.role_title,
        job_id="" if jd.job_id_generated else jd.job_id,
    )  # fmt: skip
    linked_folder = (
        files.archive_dir if settings.link_dir.strip() and synced.warning is None else None
    )
    repo = TrackerRepo(settings.data_dir / "tailrd.db")
    text_hash = jd_hash(jd.raw_text)
    existing = repo.find_existing(
        jd.company, jd.role_title, jd.job_id, text_hash, job_id_is_real=not jd.job_id_generated
    )
    version = _cv_version(runs, options)
    if existing is not None and existing.id is not None:
        repo.update(
            existing.id,
            run_dir=str(files.archive_dir),
            job_url=jd.source_url if jd.source_url and not existing.job_url else None,
            # After sending, the CV that went out stays the recorded one.
            cv_version=version if existing.status == "draft" else None,
        )
        application = repo.get(existing.id) or existing
    else:
        application = repo.add(
            Application(
                company=jd.company,
                role=jd.role_title,
                job_id=jd.job_id,
                jd_hash=text_hash,
                run_dir=str(files.archive_dir),
                created_at=moment,
                job_url=jd.source_url or "",
                cv_version=version,
            )
        )
    DraftStore(settings.data_dir / "drafts").close_matching(jd, text_hash=text_hash)
    return RunResult(
        files, runs, application, analyses, warnings, linked_folder, existing is not None, moment,
        review.notes if review is not None else {},
    )  # fmt: skip


def _is_cv_pdf(name: str) -> bool:
    low = name.lower()
    return low.endswith(".pdf") and (low.startswith("cv_") or "_cv_" in low or "_cv." in low)


def _pdf_lang(name: str, default: Lang) -> Lang:
    low = name.lower()
    if low.endswith("_de.pdf"):
        return "de"
    if low.endswith("_en.pdf"):
        return "en"
    return default


def restore_run_from_folder(
    settings: Settings,
    application: Application,
    jd: JobDescription,
    profile: Profile,
    registry: TemplateRegistry,
    *,
    answers: dict[str, str] | None = None,
    known_gaps: set[str] | None = None,
    today: date | None = None,
) -> RunResult | None:
    """Rebuild a RunResult for an already-generated application folder (zero AI calls), so
    reopening a tracked draft opens the Fit report & PDFs page directly."""
    folder = resolve_run_dir(settings.output_dir, settings.link_dir, application.run_dir)
    if folder is None or not folder.is_dir():
        return None
    pdfs = sorted(
        (p for p in folder.iterdir() if p.is_file() and p.suffix.lower() == ".pdf"),
        key=lambda p: (0 if _is_cv_pdf(p.name) else 1, p.name.casefold()),
    )
    if not pdfs:
        return None
    cv_pdfs = [p for p in pdfs if _is_cv_pdf(p.name)] or pdfs[:1]
    day = today or date.today()
    analyses: dict[Lang, Analysis] = {}
    for cv_path in cv_pdfs:
        lang = _pdf_lang(cv_path.name, jd.language)
        if lang in analyses:
            continue
        layout = cv_layout_for(
            registry, profile.preferences.preferred_layout or DEFAULT_CV_LAYOUT[lang], lang
        )
        try:
            pdf_report = analyse_pdf(cv_path.read_bytes())
        except OSError:
            continue
        cv_content = write_cv(profile, jd, None, lang, today=day).cv
        analysis, _detail = build_analysis(
            ReportInput(
                profile=profile,
                jd=jd,
                lang=lang,
                cv=cv_content,
                pdf=pdf_report,
                manifest=layout.manifest,
                answers=answers or {},
                known_gaps=known_gaps or set(),
                today=day,
                provider="none",
                is_local=True,
                writer="rules",
                past=_past_results(settings, jd, day),
            )
        )
        analyses[lang] = analysis
    if not analyses:
        return None
    other_files = sorted(
        p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in (".docx", ".md", ".txt")
    )
    upload_ready = (
        sorted(
            p
            for p in folder.parent.iterdir()
            if p.is_file() and p.suffix.lower() in (".pdf", ".docx")
        )
        if folder.parent.is_dir()
        else []
    )
    needs_edit = [
        p
        for p in upload_ready
        if p.name.startswith("CoverLetter_") and letter_needs_edit(folder, p.stem)
    ]
    return RunResult(
        files=WrittenFiles(
            archive_dir=folder,
            archive=[*pdfs, *other_files],
            upload_ready=[p for p in upload_ready if p not in needs_edit],
            needs_edit=needs_edit,
        ),
        runs=[],
        application=application,
        analyses=analyses,
        link=folder if settings.link_dir.strip() else None,
        application_updated=True,
        moment=application.last_changed,
    )


@dataclass
class LetterRewrite:
    files: WrittenFiles
    letters: dict[Lang, LetterResult]
    fits: dict[Lang, FitResult[LetterContent]]
    warnings: list[str]


def rewrite_letters(
    settings: Settings,
    profile: Profile,
    jd: JobDescription,
    options: ApplicationOptions,
    llm: LlmClient | None,
    application: Application,
    *,
    language: Literal["auto", "de", "en", "both"] = "auto",
    answers: list[tuple[str, str]] | None = None,
    registry: TemplateRegistry | None = None,
    renderer_factory: RendererFactory = _default_renderer,
    on_progress: Callable[[str], None] | None = None,
) -> LetterRewrite:
    """Write only the cover letter of an application again. Its CV, fit report and tracker entry
    stay as they are. If the AI letter fails, the old letter stays too."""
    folder = resolve_run_dir(settings.output_dir, settings.link_dir, application.run_dir)
    cvs = sorted(p for p in folder.glob("*.pdf") if _is_cv_pdf(p.name)) if folder else []
    if folder is None or not cvs:
        raise ProfileValidationError(
            "The documents of this application were not found, so there is no letter to replace."
        )
    by_lang: dict[Lang, Path] = {
        lang: p for p in cvs for lang in ("de", "en") if p.stem.lower().endswith(f"_{lang}")
    }
    tagged = bool(by_lang)
    if not tagged:  # one language: the one the CV is written in
        found = detect_language(analyse_pdf(cvs[0].read_bytes()).text).lang
        by_lang = {found: cvs[0]}
    langs: list[Lang] = list(by_lang) if language == "auto" or language == "both" else [language]
    if any(lang not in by_lang for lang in langs):
        raise ProfileValidationError("This application has no CV in that language.")
    setup = run_setup(
        settings, profile, jd,
        options.model_copy(update={"language": "both" if len(langs) > 1 else langs[0]}),
        llm, answers=answers, registry=registry, on_progress=on_progress,
    )  # fmt: skip
    letters: dict[Lang, LetterResult] = {}
    fits: dict[Lang, FitResult[LetterContent]] = {}
    docs: list[DocFile] = []
    with renderer_factory() as renderer:
        for lang in langs:
            letter, fit, layout = write_and_fit_letter(setup, renderer, lang)
            fallback = letter.source == "template"
            if fallback and llm is not None:
                raise VerificationError(
                    "The AI letter failed again, so your files were not changed. "
                    + " ".join(letter.warnings[-1:])
                )
            letters[lang], fits[lang] = letter, fit
            setup.warnings.extend(
                f"{lang.upper()}: {w}" if len(langs) > 1 else w for w in letter.warnings
            )
            docs.append(DocFile("letter", lang, fit.pdf, needs_edit=fallback))
            if options.export_docx:
                word = letter_to_docx(
                    fit.content, profile, jd, setup.options.model_copy(update={"language": lang}),
                    layout.manifest, fit.font_pt, setup.assets, fit.spacing,
                )  # fmt: skip
                docs.append(DocFile("letter", lang, word, "docx", needs_edit=fallback))
    files = write_letters(
        folder.parent.parent, folder, profile.contact.full_name, application.role, docs,
        tagged=tagged, copies=_is_latest_in_company(folder, list(by_lang.values())),
    )  # fmt: skip
    setup.progress("Saved the cover letter")
    return LetterRewrite(files, letters, fits, setup.warnings)


def apply_review_note(
    settings: Settings,
    profile: Profile,
    jd: JobDescription,
    options: ApplicationOptions,
    llm: LlmClient | None,
    run: RunResult,
    lang: Lang,
    index: int,
    *,
    answers: list[tuple[str, str]] | None = None,
    answer_keys: dict[str, str] | None = None,
    known_gaps: set[str] | None = None,
    registry: TemplateRegistry | None = None,
    renderer_factory: RendererFactory = _default_renderer,
    on_progress: Callable[[str], None] | None = None,
) -> RunResult:
    """Put one reviewer's proposed wording into the documents of a finished run and save them
    again. No AI call. Nothing is written when a check refuses the wording."""
    notes = run.reviews.get(lang, [])
    old = next((r for r in run.runs if r.lang == lang), None)
    if old is None or run.moment is None or not 0 <= index < len(notes):
        raise ProfileValidationError("That note is no longer there. Open the report again.")
    note, moment = notes[index], run.moment
    if note.applied or not note.replaces:
        raise ProfileValidationError("That wording cannot be applied.")
    setup = run_setup(
        settings, profile, jd, options, llm, answers=answers, answer_keys=answer_keys,
        known_gaps=known_gaps, registry=registry, now=lambda: moment, on_progress=on_progress,
    )  # fmt: skip
    setup.warnings = list(run.warnings)
    ledger = build_ledger(profile, answers)
    if options.start_date:
        ledger.add("extra.start_date", f"Available from: {options.start_date}")
    before = old.letter_fit.content if old.letter_fit else None
    cv, letter = apply_wording(
        old.cv_fit.content, before, note.replaces, note.rewrite, ledger, jd
    )  # fmt: skip
    with renderer_factory() as renderer:
        if cv != old.cv_fit.content:
            fit, report, _manifest = fit_cv(setup, renderer, lang, cv)
            setup.warnings.extend(_dropped_note(lang, fit))
            new = replace(old, cv_fit=fit, cv_pdf=report)
        else:
            assert letter is not None  # noqa: S101 - one of the two documents has changed
            new = replace(old, letter_fit=fit_letter(setup, renderer, lang, letter)[0])
    setup.warnings = list(dict.fromkeys(setup.warnings))
    done = [
        n.model_copy(update={"applied": True})
        if n is note
        else n  # a passage that has just changed cannot be replaced a second time
        if n.applied or swap_wording(cv, letter, n.replaces, n.rewrite)
        else n.model_copy(update={"replaces": ""})
        for n in notes
    ]
    return finalize_run(
        setup, [new if r is old else r for r in run.runs],
        PanelResult({**run.reviews, lang: done}, []),
    )  # fmt: skip


def _is_latest_in_company(folder: Path, cvs: list[Path]) -> bool:
    """Whether the CV copies in the company folder are this application's: the last run there may
    have been for another role."""
    copies = {p.read_bytes() for p in folder.parent.glob("CV_*.pdf")}
    return all(p.read_bytes() in copies for p in cvs)


def summarize_run(result: RunResult, settings: Settings, options: ApplicationOptions) -> RunSummary:
    formats = ["pdf", "docx"] if options.export_docx else ["pdf"]
    docs = [
        DocumentRef(
            kind=kind,
            language=r.lang,
            format=fmt,
            needs_edit=kind == "letter" and r.letter_needs_edit,
        )
        for r in result.runs
        for kind in (("cv", "letter") if r.letter_fit is not None else ("cv",))
        for fmt in formats
    ]
    folder = result.files.archive_dir.name
    for base in (settings.effective_output_dir, settings.output_dir):
        try:
            folder = str(result.files.archive_dir.relative_to(base))
            break
        except ValueError:
            continue
    return RunSummary(
        application_id=result.application.id,
        output_folder=folder,
        documents=docs,
        ats_score={k: a.ats.score for k, a in result.analyses.items()},
        recommendation={k: a.recommendation for k, a in result.analyses.items()},
        keyword_match={
            k: f"{a.keyword_match} ({a.keyword_match_range[0]}-{a.keyword_match_range[1]}%, estimate)"
            for k, a in result.analyses.items()
        },
        interview_chance={
            k: f"{a.interview_chance}. {a.interview_note}" for k, a in result.analyses.items()
        },
        warnings=result.warnings,
        updated_existing=result.application_updated,
        second_opinions=dict(result.reviews),
    )


def engine_for(settings: Settings) -> Literal["classic", "graph"]:
    """`auto` uses LangGraph when the optional extra is installed, else the classic loop."""
    if settings.engine == "classic":
        return "classic"
    from tailrd.extras import is_installed, require

    if settings.engine == "graph":
        require("graph")
        return "graph"
    return "graph" if is_installed("graph") else "classic"


def run_application(
    settings: Settings,
    profile: Profile,
    jd: JobDescription,
    options: ApplicationOptions,
    llm: LlmClient | None,
    *,
    answers: list[tuple[str, str]] | None = None,
    answer_keys: dict[str, str] | None = None,
    known_gaps: set[str] | None = None,
    registry: TemplateRegistry | None = None,
    renderer_factory: RendererFactory = _default_renderer,
    now: Callable[[], datetime] = datetime.now,
    on_progress: Callable[[str], None] | None = None,
) -> RunResult:
    """Run the whole pipeline. The timestamp is taken once, so a rerun with the same clock overwrites."""
    setup = run_setup(
        settings, profile, jd, options, llm, answers=answers, answer_keys=answer_keys,
        known_gaps=known_gaps, registry=registry, now=now, on_progress=on_progress,
    )  # fmt: skip
    if engine_for(settings) == "graph":
        from tailrd.graph.generation import run_generation_graph

        return run_generation_graph(setup, renderer_factory)
    runs: list[LanguageRun] = []
    with renderer_factory() as renderer:
        for lang in languages_of(options.language):
            cv_run = start_cv(setup, lang)
            while cv_needs_repair(cv_run):
                if not cv_repair(cv_run):
                    break
            runs.append(finish_language(setup, renderer, lang, cv_finish(cv_run)))
    return finalize_run(setup, runs, review_runs(setup, runs))
