"""Best-fit role advisor and Master CV generator (German & English)."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Literal

from pydantic import Field

from tailrd.config import Settings
from tailrd.errors import ConfigError, LlmSchemaError, LlmUnavailableError
from tailrd.fsutil import ensure_inside, write_atomic
from tailrd.generate.cv_writer import write_cv
from tailrd.generate.fitter import drop_one, fill_page, fit_pages
from tailrd.llm.base import LlmClient, LlmRequest
from tailrd.llm.payload import GuardedLlmClient, build_ledger
from tailrd.llm.prompt_loader import load_prompt
from tailrd.logging_setup import get_logger
from tailrd.models.base import TailrdModel
from tailrd.models.documents import ApplicationOptions, CvContent, Lang
from tailrd.models.jd import JobDescription, Requirement, Seniority
from tailrd.models.profile import Profile
from tailrd.output.mirror import sync_and_clean_output
from tailrd.output.writer import _full_role_part, person_part
from tailrd.pipeline import (
    MAX_PAGES,
    RendererFactory,
    assets_for,
    cv_layout_for,
    font_range,
    languages_of,
)
from tailrd.profile.registry import ProfileRegistry
from tailrd.profile.store import ProfileStore
from tailrd.render.chromium import ChromiumRenderer
from tailrd.render.context import cv_context
from tailrd.render.docx_export import cv_to_docx
from tailrd.render.engine import Layout, TemplateRegistry, render_html
from tailrd.render.pdf import analyse_pdf, check_pdf

log = get_logger("generate.roles")

MASTER_CV_DIR = "_MasterCVs"
FitLevel = Literal["strong", "good"]


class SuggestedRole(TailrdModel):
    title_en: str
    title_de: str
    fit_level: FitLevel = "strong"
    seniority: Seniority = "mid"
    why_fit: str
    matching_skills: list[str] = Field(default_factory=list)
    focus_areas: list[str] = Field(default_factory=list)
    gaps_to_watch: list[str] = Field(default_factory=list)


class RoleSuggestionList(TailrdModel):
    roles: list[SuggestedRole] = Field(default_factory=list)


class SavedRoleSuggestions(TailrdModel):
    generated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    source: Literal["llm", "rules"] = "rules"
    provider: str = "none"
    roles: list[SuggestedRole] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


@dataclass
class MasterCvResult:
    role_title: str
    output_dir: Path
    files: list[Path] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def _heuristic_roles(profile: Profile) -> list[SuggestedRole]:
    """Deterministic fallback when no AI model is available."""
    seen: set[str] = set()
    roles: list[SuggestedRole] = []
    top_skills = [s.name for s in profile.skills[:8]]
    for exp in sorted(profile.experience, key=lambda e: e.start.sort_key(), reverse=True):
        title = exp.title.strip()
        if not title or title.casefold() in seen:
            continue
        seen.add(title.casefold())
        skills = list(dict.fromkeys([*exp.technologies, *top_skills]))[:8]
        roles.append(
            SuggestedRole(
                title_en=title,
                title_de=title,
                fit_level="strong" if len(roles) < 2 else "good",
                seniority="mid",
                why_fit=f"Directly backed by your experience as {title} at {exp.company}.",
                matching_skills=skills,
                focus_areas=[b.text[:100] for b in exp.bullets[:3] if b.text.strip()],
            )
        )
        if len(roles) >= 5:
            break
    if not roles:
        roles.append(
            SuggestedRole(
                title_en="Software Engineer",
                title_de="Softwareentwickler",
                fit_level="good",
                seniority="mid",
                why_fit="General technical role based on your profile skills.",
                matching_skills=top_skills,
            )
        )
    return roles


def suggest_roles(profile: Profile, llm: LlmClient | None) -> SavedRoleSuggestions:
    """Suggest best-fit target roles grounded strictly in the candidate's profile ledger."""
    warnings: list[str] = []
    if llm is None:
        warnings.append("No AI model used: roles were derived from your past job titles.")
        return SavedRoleSuggestions(
            source="rules",
            provider="none",
            roles=_heuristic_roles(profile),
            warnings=warnings,
        )

    guarded = GuardedLlmClient(llm, profile)
    ledger = build_ledger(profile)
    prompt = load_prompt("role_suggest")
    req = LlmRequest(
        system=prompt.text,
        user=f"Candidate facts:\n{ledger.render()}",
        task="write",
        temperature=0.3,
    )
    try:
        parsed = guarded.complete_json(req, RoleSuggestionList)
        roles = [r for r in parsed.roles if r.title_en.strip() or r.title_de.strip()]
        if not roles:
            raise LlmSchemaError("The AI model returned no role suggestions.")
        return SavedRoleSuggestions(
            source="llm",
            provider=llm.provider,
            roles=roles[:8],
            warnings=warnings,
        )
    except (LlmUnavailableError, LlmSchemaError, ConfigError) as exc:
        log.warning("Role suggestion failed, using rules: %s", exc.detail or exc.user_message)
        warnings.append(f"{exc.user_message} Derived roles from your past job titles instead.")
        return SavedRoleSuggestions(
            source="rules",
            provider=llm.provider,
            roles=_heuristic_roles(profile),
            warnings=warnings,
        )


def suggestions_path(profile_dir: Path) -> Path:
    return profile_dir / "suggested_roles.json"


def load_suggestions(profile_dir: Path) -> SavedRoleSuggestions | None:
    path = suggestions_path(profile_dir)
    if not path.is_file():
        return None
    try:
        return SavedRoleSuggestions.model_validate_json(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def save_suggestions(profile_dir: Path, data: SavedRoleSuggestions) -> Path:
    path = suggestions_path(profile_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    write_atomic(
        path, json.dumps(data.model_dump(mode="json"), indent=2, ensure_ascii=False).encode("utf-8")
    )
    return path


def _role_as_jd(role: SuggestedRole, lang: Lang) -> JobDescription:
    """Turn a suggested target role into a synthetic JobDescription for Master CV tailoring."""
    title = (role.title_de if lang == "de" else role.title_en).strip() or role.title_en.strip()
    keywords = list(dict.fromkeys([*role.matching_skills, *role.focus_areas]))
    must_have = [Requirement(text=s, kind="tool") for s in role.matching_skills[:8]]
    nice_to_have = [Requirement(text=f, kind="domain") for f in role.focus_areas[:5]]
    lines = [
        f"Target role: {title}",
        f"Why fit: {role.why_fit}",
        f"Core skills: {', '.join(role.matching_skills)}",
        f"Key focus areas: {'; '.join(role.focus_areas)}",
    ]
    return JobDescription(
        company="Master CV",
        role_title=title,
        job_id="",
        job_id_generated=True,
        language=lang,
        seniority=role.seniority,
        must_have=must_have,
        nice_to_have=nice_to_have,
        keywords=keywords,
        raw_text="\n".join(lines),
    )


def role_slug(role: SuggestedRole) -> str:
    """Folder slug used under output/_MasterCVs/ for a suggested role."""
    return _full_role_part(role.title_en or role.title_de) or "Master-CV"


def generate_master_cv(
    profile: Profile,
    role: SuggestedRole,
    settings: Settings,
    *,
    llm: LlmClient | None,
    language: Literal["both", "de", "en"] = "both",
    layout_id: str | None = None,
    include_photo: bool = False,
    include_signature: bool = False,
    include_certifications: bool = True,
    include_docx: bool = True,
    one_page: bool = False,
    store: ProfileStore | None = None,
    registry: TemplateRegistry | None = None,
    renderer_factory: RendererFactory = ChromiumRenderer,
    today: date | None = None,
) -> MasterCvResult:
    """Generate a tailored Master CV (PDF + optional DOCX) in DE, EN, or both for a suggested role."""
    today = today or date.today()
    store = store or ProfileStore(settings.profile_dir)
    registry = registry or TemplateRegistry()
    assets = assets_for(profile, store)
    guarded = GuardedLlmClient(llm, profile) if llm is not None else None

    langs = languages_of(language)
    is_multi = len(langs) > 1
    person = person_part(profile.contact.full_name)
    written: list[Path] = []
    warnings: list[str] = []
    synced = sync_and_clean_output(
        settings.link_dir, settings.output_dir, db_path=settings.data_dir / "tailrd.db"
    )
    if synced.warning:
        warnings.append(synced.warning)
    slug = role_slug(role)
    own_dir = synced.active_dir / ProfileRegistry(settings.data_dir).output_sub()
    out_dir = own_dir / MASTER_CV_DIR / slug
    ensure_inside(synced.active_dir, out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    place = profile.preferences.default_place or profile.contact.address.city or ""
    prefer = layout_id or profile.preferences.preferred_layout

    with renderer_factory() as renderer:
        for lang in langs:
            jd = _role_as_jd(role, lang)
            default_id = "lebenslauf_de" if lang == "de" else "international_en"
            chosen = prefer if prefer and ("cv", prefer) in registry.layouts else default_id
            cv_layout = cv_layout_for(registry, chosen, lang)
            manifest = cv_layout.manifest
            opts = ApplicationOptions(
                language=lang,
                layout=manifest.id,
                include_photo=include_photo
                and manifest.photo.supported
                and assets.photo is not None,
                include_signature=include_signature
                and manifest.signature.supported
                and assets.signature is not None,
                include_certifications=include_certifications,
                place=place,
                date=today,
                export_docx=include_docx,
                cv_one_page=one_page,
                include_letter=False,
                cv_mode="tailored",
                font_family=settings.doc_font,
                font_size_pt=settings.doc_font_size or None,
                line_spacing=settings.doc_line_spacing,
            )
            cv_res = write_cv(
                profile,
                jd,
                guarded,
                lang,
                order="chronological",
                include_certifications=include_certifications,
                today=today,
            )
            warnings.extend(cv_res.warnings)

            def render_cv(
                content: CvContent,
                font_pt: float,
                spacing: float | None = None,
                gap: float = 0.0,
                *,
                _layout: Layout = cv_layout,
                _opts: ApplicationOptions = opts,
            ) -> bytes:
                ctx = cv_context(
                    _layout,
                    content,
                    profile,
                    _opts,
                    assets,
                    font_pt=font_pt,
                    line_spacing=spacing,
                    gap_extra=gap,
                )
                return renderer.render(render_html(_layout, ctx))

            start_pt, min_pt = font_range(manifest, opts.font_size_pt)
            if one_page:
                fit = fit_pages(
                    render_cv,
                    cv_res.cv,
                    target_pages=1,
                    font_pt=start_pt,
                    min_pt=min_pt,
                    drop=drop_one,
                    render_spaced=render_cv,
                    spacing=opts.line_spacing,
                )
            else:
                fit = fit_pages(
                    render_cv,
                    cv_res.cv,
                    target_pages=MAX_PAGES,
                    font_pt=start_pt,
                    min_pt=min_pt,
                )
            fit = fill_page(
                render_cv,
                fit,
                spacing=opts.line_spacing,
                max_font_pt=start_pt if opts.font_size_pt else min(start_pt + 1.0, 12.0),
            )
            if fit.dropped:
                warnings.append(
                    f"{lang.upper()}: to fit the page, removed: {', '.join(fit.dropped)}."
                )

            expected_imgs = int(
                bool(opts.include_photo and "photo" in manifest.images_allowed and assets.photo)
            ) + int(
                bool(
                    opts.include_signature
                    and "signature" in manifest.images_allowed
                    and assets.signature
                )
            )
            check_pdf(analyse_pdf(fit.pdf), manifest, expected_images=expected_imgs)

            lang_role_slug = _full_role_part(jd.role_title) or slug
            suffix = f"_{lang.upper()}" if is_multi else ""
            pdf_name = f"{person}_CV_{lang_role_slug}{suffix}.pdf"
            pdf_path = out_dir / pdf_name
            ensure_inside(out_dir, pdf_path)
            write_atomic(pdf_path, fit.pdf)
            written.append(pdf_path)

            if include_docx:
                docx_bytes = cv_to_docx(
                    fit.content,
                    profile,
                    opts,
                    manifest,
                    fit.font_pt,
                    assets,
                    fit.spacing,
                    fit.gap_mm,
                )
                docx_path = out_dir / f"{person}_CV_{lang_role_slug}{suffix}.docx"
                ensure_inside(out_dir, docx_path)
                write_atomic(docx_path, docx_bytes)
                written.append(docx_path)

    return MasterCvResult(
        role_title=role.title_en or role.title_de,
        output_dir=out_dir,
        files=written,
        warnings=list(dict.fromkeys(warnings)),
    )


def list_master_cvs(output_dir: Path) -> list[dict[str, object]]:
    """List previously generated Master CV folders and their files."""
    root = output_dir / MASTER_CV_DIR
    if not root.is_dir():
        return []
    groups: list[dict[str, object]] = []
    for folder in sorted(
        (p for p in root.iterdir() if p.is_dir()), key=lambda p: p.stat().st_mtime, reverse=True
    ):
        files = sorted(
            (f for f in folder.iterdir() if f.is_file() and f.suffix in (".pdf", ".docx")),
            key=lambda f: f.name,
        )
        if files:
            groups.append(
                {
                    "slug": folder.name,
                    "title": folder.name.replace("-", " "),
                    "files": [
                        {
                            "name": f.name,
                            "ext": f.suffix.lstrip(".").upper(),
                            "rel": f"{folder.name}/{f.name}",
                        }
                        for f in files
                    ],
                }
            )
    return groups
