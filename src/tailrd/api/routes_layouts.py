"""Layout preview images shown in the layout pickers."""

from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import Response

from tailrd.errors import RenderError
from tailrd.render.engine import TemplateRegistry
from tailrd.render.preview import Kind, layout_preview_png

router = APIRouter()


def _preview(request: Request, kind: Kind, layout_id: str, lang: str) -> Response:
    registry: TemplateRegistry = request.app.state.registry
    if (kind, layout_id) not in registry.layouts or lang not in ("de", "en"):
        return Response(status_code=404)
    cache_dir = request.app.state.settings.data_dir / "cache" / "layout-previews"
    try:
        png = layout_preview_png(registry, layout_id, lang, cache_dir, kind)  # type: ignore[arg-type]
    except RenderError:
        return Response(status_code=503)
    return Response(png, media_type="image/png", headers={"Cache-Control": "private, max-age=3600"})


@router.get("/layouts/{layout_id}/preview.png")
def cv_layout_preview(request: Request, layout_id: str, lang: str = "en") -> Response:
    return _preview(request, "cv", layout_id, lang)


@router.get("/layouts/letter/{layout_id}/preview.png")
def letter_layout_preview(request: Request, layout_id: str, lang: str = "en") -> Response:
    return _preview(request, "letter", layout_id, lang)
