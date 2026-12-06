"""Dedicated Demo & How-to-Use page. Keeps demo runs isolated in data/demo and output/demo."""

from __future__ import annotations

from datetime import date
from pathlib import Path

from fastapi import APIRouter, Form, Request
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse, Response

from tailrd.api.routes_profile import error_page, render_page
from tailrd.apply import make_options
from tailrd.config import Settings
from tailrd.errors import OutputPathError, ProfileValidationError, TailrdError
from tailrd.fsutil import ensure_inside
from tailrd.jd.extractor import extract_jd
from tailrd.models.profile import Profile
from tailrd.paths import SAMPLES_DIR
from tailrd.pipeline import assets_for, run_application
from tailrd.profile.store import ProfileStore
from tailrd.render.engine import TemplateRegistry

router = APIRouter()


def _demo_dirs(settings: Settings) -> tuple[Path, Path]:
    return settings.data_dir / "demo", settings.output_dir / "demo"


def _existing_demo_pdfs(demo_out: Path) -> list[str]:
    if not demo_out.is_dir():
        return []
    return sorted(p.relative_to(demo_out).as_posix() for p in demo_out.glob("*/*.pdf"))


@router.get("/demo", response_class=HTMLResponse)
async def demo_page(request: Request) -> Response:
    s: Settings = request.app.state.settings
    _, demo_out = _demo_dirs(s)
    last_demo = getattr(request.app.state, "last_demo", None)
    ctx = {
        "demo_pdfs": _existing_demo_pdfs(demo_out),
        "demo_out": str(demo_out.resolve()),
        "last_demo": last_demo,
    }
    return render_page(request, "demo.html", ctx)


@router.post("/demo/run")
def run_demo_web(request: Request, job_lang: str = Form("de")) -> Response:
    base: Settings = request.app.state.settings
    demo_data, demo_out = _demo_dirs(base)
    demo_settings = base.model_copy(
        update={"data_dir": demo_data, "output_dir": demo_out, "link_dir": ""}
    )
    store = ProfileStore(demo_settings.profile_dir)
    sample_profile = SAMPLES_DIR / "profile.sample.json"
    job_file = SAMPLES_DIR / ("jd_en.txt" if job_lang == "en" else "jd_de.txt")
    try:
        if not sample_profile.is_file() or not job_file.is_file():
            raise ProfileValidationError("Demo files were not found in samples/.")
        profile = Profile.model_validate_json(sample_profile.read_text(encoding="utf-8"))
        store.save(profile)
        jd = extract_jd(job_file.read_text(encoding="utf-8"), None).jd
        registry: TemplateRegistry = request.app.state.registry
        options = make_options(
            profile, jd, registry, assets_for(profile, store), date.today(), language="both"
        )
        result = run_application(demo_settings, profile, jd, options, None, registry=registry)
    except TailrdError as exc:
        return error_page(request, exc, "/demo")

    first_analysis = next(iter(result.analyses.values()), None)
    request.app.state.last_demo = {
        "company": jd.company,
        "role": jd.role_title,
        "analysis": first_analysis,
        "archive_dir": str(result.files.archive_dir),
        "files": [p.relative_to(demo_out).as_posix() for p in result.files.upload_ready],
    }
    return RedirectResponse("/demo", status_code=303)


@router.get("/demo/files/{filename:path}")
async def demo_file(request: Request, filename: str) -> Response:
    if "\\" in filename or not filename.endswith(".pdf"):
        return Response(status_code=404)
    _, demo_out = _demo_dirs(request.app.state.settings)
    try:
        target = ensure_inside(demo_out, demo_out / filename)
    except OutputPathError:
        return Response(status_code=404)
    if not target.is_file():
        return Response(status_code=404)
    return FileResponse(target, media_type="application/pdf", headers={"Cache-Control": "no-store"})
