"""Web routes for best-fit role advisor and Master CV generation (DE & EN)."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Form, Request
from fastapi.responses import FileResponse, HTMLResponse, Response

from tailrd.api.routes_profile import (
    _llm,
    error_page,
    profile_service,
    redirect,
    render_page,
    set_flash,
)
from tailrd.errors import ProfileValidationError, TailrdError
from tailrd.fsutil import ensure_inside
from tailrd.generate.role_advisor import (
    MASTER_CV_DIR,
    SuggestedRole,
    generate_master_cv,
    list_master_cvs,
    load_suggestions,
    role_slug,
    save_suggestions,
    suggest_roles,
)
from tailrd.pipeline import assets_for

router = APIRouter()

_VALID_LANGS: dict[str, Literal["both", "de", "en"]] = {"both": "both", "de": "de", "en": "en"}


@router.get("/roles", response_class=HTMLResponse)
async def roles_page(request: Request) -> Response:
    settings = request.app.state.settings
    service = profile_service(request)
    profile = service.store.load()
    flash, request.app.state.flash = request.app.state.flash, None
    suggestions = load_suggestions(settings.profile_dir) if profile else None
    master_cvs = list_master_cvs(settings.effective_output_dir)
    by_slug = {str(g["slug"]): g["files"] for g in master_cvs}
    matched_slugs: set[str] = set()
    role_files: list[object] = []
    if suggestions:
        for role in suggestions.roles:
            slug = role_slug(role)
            files = by_slug.get(slug, [])
            if files:
                matched_slugs.add(slug)
            role_files.append(files)
    other_master_cvs = [g for g in master_cvs if str(g["slug"]) not in matched_slugs]
    assets = assets_for(profile, service.store) if profile else None
    cv_layouts = [(m.id, m.name) for m in request.app.state.registry.list("cv")]
    return render_page(
        request,
        "roles.html",
        {
            "profile": profile,
            "suggestions": suggestions,
            "role_files": role_files,
            "master_cvs": other_master_cvs,
            "cv_layouts": cv_layouts,
            "has_photo": bool(assets and assets.photo),
            "has_signature": bool(assets and assets.signature),
            "has_certifications": bool(profile and profile.certifications),
            "flash": flash,
            "master_dir": str(settings.effective_output_dir / MASTER_CV_DIR),
        },
    )


@router.post("/roles/suggest")
def roles_suggest(request: Request, use_ai: str = Form("1")) -> Response:
    settings = request.app.state.settings
    profile = profile_service(request).store.load()
    if profile is None:
        return error_page(
            request,
            ProfileValidationError("Add your profile first so Tailrd can suggest matching roles."),
            "/profile",
        )
    llm = _llm(request) if use_ai == "1" else None
    try:
        result = suggest_roles(profile, llm)
        save_suggestions(settings.profile_dir, result)
    except TailrdError as exc:
        return error_page(request, exc, "/roles")
    set_flash(
        request,
        f"Found {len(result.roles)} best-fit role"
        + ("" if len(result.roles) == 1 else "s")
        + (" using AI." if result.source == "llm" else " from your profile."),
    )
    return redirect("/roles")


@router.post("/roles/master-cv")
def roles_master_cv(
    request: Request,
    role_index: int = Form(-1),
    custom_role: str = Form(""),
    language: str = Form("both"),
    layout: str = Form(""),
    include_photo: str = Form(""),
    include_signature: str = Form(""),
    include_certifications: str = Form(""),
    include_docx: str = Form("1"),
    one_page: str = Form(""),
    use_ai: str = Form("1"),
) -> Response:
    settings = request.app.state.settings
    service = profile_service(request)
    profile = service.store.load()
    if profile is None:
        return error_page(
            request,
            ProfileValidationError("Add your profile first before generating a Master CV."),
            "/profile",
        )

    role: SuggestedRole | None = None
    if role_index >= 0:
        saved = load_suggestions(settings.profile_dir)
        if saved and 0 <= role_index < len(saved.roles):
            role = saved.roles[role_index]
    if role is None:
        cleaned = custom_role.strip()
        if not cleaned:
            return error_page(
                request,
                ProfileValidationError("Pick a suggested role or enter a target role title."),
                "/roles",
            )
        role = SuggestedRole(
            title_en=cleaned,
            title_de=cleaned,
            why_fit=f"Master CV tailored for {cleaned}.",
            matching_skills=[s.name for s in profile.skills[:12]],
        )

    lang_choice = _VALID_LANGS.get(language.strip().lower(), "both")
    llm = _llm(request) if use_ai == "1" else None
    try:
        res = generate_master_cv(
            profile,
            role,
            settings,
            llm=llm,
            language=lang_choice,
            layout_id=layout.strip() or None,
            include_photo=bool(include_photo),
            include_signature=bool(include_signature),
            include_certifications=bool(include_certifications),
            include_docx=bool(include_docx),
            one_page=bool(one_page),
            store=service.store,
            registry=request.app.state.registry,
        )
    except TailrdError as exc:
        return error_page(request, exc, "/roles")

    pdf_count = sum(1 for f in res.files if f.suffix == ".pdf")
    set_flash(
        request,
        f'Generated Master CV for "{res.role_title}" ({pdf_count} PDF'
        + ("" if pdf_count == 1 else "s")
        + f", {len(res.files)} files total).",
    )
    anchor = f"#role-{role_index}" if role_index >= 0 else "#master-cvs"
    return redirect(f"/roles{anchor}")


@router.get("/roles/files/{slug}/{filename}")
async def download_master_cv(request: Request, slug: str, filename: str) -> Response:
    root = request.app.state.settings.effective_output_dir / MASTER_CV_DIR
    try:
        target = ensure_inside(root, root / slug / filename)
    except TailrdError as exc:
        return error_page(request, exc, "/roles")
    if not target.is_file() or target.suffix not in (".pdf", ".docx"):
        return Response(status_code=404)
    if target.suffix == ".pdf":
        return FileResponse(
            target,
            media_type="application/pdf",
            headers={"Content-Disposition": f'inline; filename="{Path(filename).name}"'},
        )
    return FileResponse(
        target,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        filename=Path(filename).name,
    )
