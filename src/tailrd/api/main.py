"""App factory with local-only security middleware."""

from __future__ import annotations

import secrets
import time
from collections.abc import Awaitable, Callable
from datetime import UTC, date, datetime
from pathlib import Path
from urllib.parse import urlparse

from fastapi import FastAPI, Request, Response
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from tailrd import __version__
from tailrd.ai_status import AiStatus, ai_status, job_search_status
from tailrd.api.routes_answers import router as answers_router
from tailrd.api.routes_assets import router as assets_router
from tailrd.api.routes_generate import router as generate_router
from tailrd.api.routes_jobs import router as jobs_router
from tailrd.api.routes_layouts import router as layouts_router
from tailrd.api.routes_mail import router as mail_router
from tailrd.api.routes_profile import router as profile_router
from tailrd.api.routes_profiles import router as profiles_router
from tailrd.api.routes_roles import router as roles_router
from tailrd.api.routes_search import router as search_router
from tailrd.api.routes_settings import router as settings_router
from tailrd.api.routes_tracker import router as tracker_router
from tailrd.config import Settings, get_settings
from tailrd.errors import (
    TailrdError,
    error_context,
    extract_error_detail,
    format_error_detail_terminal,
)
from tailrd.jd.drafts import DraftStore
from tailrd.llm.base import LlmClient
from tailrd.logging_setup import get_logger
from tailrd.output.mirror import start_background_sync
from tailrd.paths import FONTS_DIR, WEB_STATIC_DIR, WEB_TEMPLATES_DIR
from tailrd.profile.registry import ProfileRegistry
from tailrd.profile.store import ProfileStore
from tailrd.render.engine import TemplateRegistry
from tailrd.tracker.repo import TrackerRepo

TOKEN_HEADER = "x-tailrd-token"  # noqa: S105
MUTATING = {"POST", "PUT", "PATCH", "DELETE"}
AI_SEEN_SECONDS = 15.0
LOCAL_HOSTS = {"127.0.0.1", "localhost", "[::1]", "::1", "testserver"}


def _host_of(value: str) -> str:
    return (urlparse(value if "//" in value else f"//{value}").hostname or "").lower()


def _load_or_create_token(data_dir: Path) -> str:
    try:
        data_dir.mkdir(parents=True, exist_ok=True)
        token_file = data_dir / ".ui_token"
        if token_file.is_file():
            existing = token_file.read_text(encoding="utf-8").strip()
            if len(existing) >= 20:
                return existing
        token = secrets.token_urlsafe(32)
        token_file.write_text(token, encoding="utf-8")
        return token
    except OSError:
        return secrets.token_urlsafe(32)


def _profile_info(settings: Settings) -> dict[str, object]:
    registry = ProfileRegistry(settings.data_dir)
    return {"active": registry.active(), "all": registry.list(), "separate": registry.separate}


def _page_ai_status(app: FastAPI) -> AiStatus:
    """The AI model's state for display. Asking a stopped Ollama takes a moment on every page, so
    its answer is kept briefly; the actions themselves always ask again."""
    s: Settings = app.state.settings
    if s.llm_provider != "ollama":
        return ai_status(s)
    key = (s.llm_base_url, s.write_model, s.extract_model)
    seen = app.state.ai_seen
    if seen is None or seen[0] != key or time.monotonic() - seen[1] > AI_SEEN_SECONDS:
        seen = app.state.ai_seen = (key, time.monotonic(), ai_status(s))
    status: AiStatus = seen[2]
    return status


def _static_url(name: str) -> str:
    """Address of a file in src/web/static that changes with the file, so browsers can keep it."""
    return f"/static/{name}?v={(WEB_STATIC_DIR / name).stat().st_mtime_ns:x}"


def create_app(settings: Settings | None = None, llm: LlmClient | None = None) -> FastAPI:
    settings = settings or get_settings()
    if settings.link_dir.strip():
        # Never block server startup on large WSL /mnt/c copies; sync existing files in background.
        start_background_sync(
            settings.link_dir, settings.output_dir, db_path=settings.data_dir / "tailrd.db"
        )
    app = FastAPI(title="Tailrd", version=__version__, docs_url=None, redoc_url=None)
    app.state.settings = settings
    app.state.token = _load_or_create_token(settings.data_dir)
    app.state.llm = llm
    app.state.pending = {}
    app.state.jobs = {}
    app.state.registry = TemplateRegistry()
    app.state.env_path = Path(".env")
    app.state.flash = None
    app.state.ai_seen = None  # (settings key, time, status) of the last Ollama check
    app.state.mail_source = None
    app.state.mail_owner = ""  # whose mailbox the last scan read, after a complete switch
    app.state.mail_pending = []
    app.state.mail_unmatched = []  # replies from the last scan that matched no application
    app.state.mail_last_folders = None
    app.state.mail_last_days = None
    templates = Jinja2Templates(
        directory=str(WEB_TEMPLATES_DIR),
        context_processors=[
            lambda request: {
                "token": request.app.state.token,
                "provider": request.app.state.settings.llm_provider,
                "is_local": request.app.state.settings.is_local_provider,
                "is_dev": request.app.state.settings.is_dev,
                "app_env": request.app.state.settings.app_env,
                "current_path": request.url.path,
                "ai_status": lambda: _page_ai_status(request.app),
                "job_search_status": lambda: job_search_status(request.app.state.settings),
                "profile_info": lambda: _profile_info(request.app.state.settings),
            }
        ],
    )
    templates.env.globals["static_url"] = _static_url
    app.state.templates = templates
    app.include_router(profile_router)
    app.include_router(profiles_router)
    app.include_router(roles_router)
    app.include_router(assets_router)
    app.include_router(answers_router)
    app.include_router(generate_router)
    app.include_router(jobs_router)
    app.include_router(search_router)
    app.include_router(mail_router)
    app.include_router(tracker_router)
    app.include_router(settings_router)
    app.include_router(layouts_router)

    if WEB_STATIC_DIR.is_dir():
        app.mount("/static", StaticFiles(directory=str(WEB_STATIC_DIR)), name="static")
    ui_fonts = FONTS_DIR / "ui"
    if ui_fonts.is_dir():
        app.mount("/fonts", StaticFiles(directory=str(ui_fonts)), name="fonts")

    @app.middleware("http")
    async def local_only_guard(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        # Rejects DNS-rebinding hosts and cross-site writes.
        if _host_of(request.headers.get("host", "")) not in LOCAL_HOSTS:
            return JSONResponse({"error": "Host not allowed."}, status_code=403)
        if request.method in MUTATING:
            origin = request.headers.get("origin")
            if origin and _host_of(origin) != _host_of(request.headers.get("host", "")):
                return JSONResponse({"error": "Cross-origin request blocked."}, status_code=403)
            sent = request.headers.get(TOKEN_HEADER, "")
            if not secrets.compare_digest(sent, request.app.state.token):
                return JSONResponse({"error": "Missing or invalid session token."}, status_code=403)
        response = await call_next(request)
        path = request.url.path
        if response.status_code < 400 and path.startswith(("/fonts/", "/static/art/")):
            response.headers["Cache-Control"] = "max-age=86400"
        elif (
            response.status_code < 400
            and path.startswith("/static/")
            and "v" in request.query_params
        ):
            response.headers["Cache-Control"] = "max-age=31536000, immutable"
        elif path.startswith("/static/"):
            response.headers["Cache-Control"] = "no-cache"
        elif "cache-control" not in response.headers and "text/html" in response.headers.get(
            "content-type", ""
        ):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(TailrdError)
    async def handle_tailrd_error(request: Request, exc: TailrdError) -> Response:
        is_dev = request.app.state.settings.is_dev
        if is_dev:
            get_logger("api").warning(
                "TailrdError: %s\n%s", exc.user_message, format_error_detail_terminal(exc)
            )
            detail = extract_error_detail(exc)
            return JSONResponse(
                {
                    "error": exc.user_message,
                    "error_type": detail.error_type,
                    "detail": detail.detail,
                    "root_cause": detail.root_cause,
                    "traceback": detail.traceback,
                },
                status_code=400,
            )
        return JSONResponse({"error": exc.user_message}, status_code=400)

    @app.exception_handler(Exception)
    async def handle_unexpected_error(request: Request, exc: Exception) -> Response:
        is_dev = request.app.state.settings.is_dev
        if is_dev:
            get_logger("api").error(
                "Unhandled error on %s %s\n%s",
                request.method,
                request.url.path,
                format_error_detail_terminal(exc),
            )
        else:
            get_logger("api").error(
                "Unhandled error on %s %s: %s", request.method, request.url.path, type(exc).__name__
            )
        accept = request.headers.get("accept", "")
        if "text/html" in accept:
            msg = None if is_dev else "An unexpected internal error occurred."
            return templates.TemplateResponse(
                request,
                "error.html",
                error_context(is_dev, exc, "/", message=msg),
                status_code=500,
            )
        if is_dev:
            detail = extract_error_detail(exc)
            return JSONResponse(
                {
                    "error": str(exc) or detail.error_type,
                    "error_type": detail.error_type,
                    "detail": detail.detail,
                    "root_cause": detail.root_cause,
                    "traceback": detail.traceback,
                },
                status_code=500,
            )
        return JSONResponse({"error": "An unexpected internal error occurred."}, status_code=500)

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok", "version": __version__}

    @app.get("/", response_class=HTMLResponse)
    async def home(request: Request) -> Response:
        store = ProfileStore(settings.profile_dir)
        try:
            profile = store.load()
        except TailrdError:
            profile = None
        repo = TrackerRepo(settings.data_dir / "tailrd.db")
        all_apps = repo.list_all()
        due_apps = repo.due(date.today(), now=datetime.now(UTC))
        flash, request.app.state.flash = request.app.state.flash, None
        ctx = {
            "flash": flash,
            "has_profile": profile is not None,
            "profile_name": profile.contact.full_name if profile else "",
            "exp_count": len(profile.experience) if profile else 0,
            "skill_count": len(profile.skills) if profile else 0,
            # Drafts have a list of their own on Home, so this one shows what was sent.
            "recent_apps": [a for a in all_apps if a.status != "draft"][:5],
            "total_apps": len(all_apps),
            "due_apps": due_apps,
            "drafts": DraftStore(settings.data_dir / "drafts").list_open(all_apps),
            "draft_apps": [a for a in all_apps if a.status == "draft"],
        }
        return templates.TemplateResponse(request, "home.html", ctx)

    return app
