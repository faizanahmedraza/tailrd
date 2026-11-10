"""App factory with local-only security middleware."""

from __future__ import annotations

import secrets
from collections.abc import Awaitable, Callable
from pathlib import Path
from urllib.parse import urlparse

from fastapi import FastAPI, Request, Response
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from tailrd import __version__
from tailrd.api.routes_assets import router as assets_router
from tailrd.api.routes_generate import router as generate_router
from tailrd.api.routes_jobs import router as jobs_router
from tailrd.api.routes_profile import router as profile_router
from tailrd.api.routes_settings import router as settings_router
from tailrd.api.routes_tracker import router as tracker_router
from tailrd.config import Settings, get_settings
from tailrd.errors import TailrdError
from tailrd.llm.base import LlmClient
from tailrd.paths import WEB_STATIC_DIR, WEB_TEMPLATES_DIR
from tailrd.profile.service import ProfileService
from tailrd.profile.store import ProfileStore
from tailrd.render.engine import TemplateRegistry

TOKEN_HEADER = "x-tailrd-token"  # noqa: S105
MUTATING = {"POST", "PUT", "PATCH", "DELETE"}
LOCAL_HOSTS = {"127.0.0.1", "localhost", "[::1]", "::1", "testserver"}


def _host_of(value: str) -> str:
    return (urlparse(value if "//" in value else f"//{value}").hostname or "").lower()


def create_app(settings: Settings | None = None, llm: LlmClient | None = None) -> FastAPI:
    settings = settings or get_settings()
    app = FastAPI(title="Tailrd", version=__version__, docs_url=None, redoc_url=None)
    app.state.settings = settings
    app.state.token = secrets.token_urlsafe(32)
    app.state.llm = llm
    app.state.pending = {}
    app.state.jobs = {}
    app.state.registry = TemplateRegistry()
    app.state.env_path = Path(".env")
    app.state.flash = None
    app.state.profile_service = ProfileService(ProfileStore(settings.profile_dir), settings)
    templates = Jinja2Templates(
        directory=str(WEB_TEMPLATES_DIR),
        context_processors=[
            lambda request: {
                "token": request.app.state.token,
                "provider": settings.llm_provider,
                "is_local": settings.is_local_provider,
            }
        ],
    )
    app.state.templates = templates
    app.include_router(profile_router)
    app.include_router(assets_router)
    app.include_router(generate_router)
    app.include_router(jobs_router)
    app.include_router(tracker_router)
    app.include_router(settings_router)

    if WEB_STATIC_DIR.is_dir():
        app.mount("/static", StaticFiles(directory=str(WEB_STATIC_DIR)), name="static")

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
        return await call_next(request)

    @app.exception_handler(TailrdError)
    async def handle_tailrd_error(_request: Request, exc: TailrdError) -> JSONResponse:
        return JSONResponse({"error": exc.user_message}, status_code=400)

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok", "version": __version__}

    @app.get("/", response_class=HTMLResponse)
    async def home(request: Request) -> Response:
        return templates.TemplateResponse(request, "home.html", {})

    return app
