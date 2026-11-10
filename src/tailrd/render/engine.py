"""Find layouts on disk, validate them, and render them with Jinja2."""

from __future__ import annotations

import base64
import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

from jinja2 import Environment, FileSystemLoader, StrictUndefined, TemplateError
from pydantic import ValidationError

from tailrd.errors import RenderError
from tailrd.paths import DOC_TEMPLATES_DIR
from tailrd.render.fonts import document_faces
from tailrd.render.manifest import Kind, Manifest

LAYOUT_FILE = "layout.html.j2"
STYLE_FILE = "style.css"


@dataclass(frozen=True)
class Layout:
    manifest: Manifest
    path: Path

    @property
    def css(self) -> str:
        return (self.path / STYLE_FILE).read_text(encoding="utf-8")


class TemplateRegistry:
    """All valid layouts under a root folder. Adding a layout means adding a folder."""

    def __init__(self, root: Path = DOC_TEMPLATES_DIR) -> None:
        self.root = root
        self.layouts: dict[tuple[str, str], Layout] = {}
        self.errors: dict[str, str] = {}
        self._scan()

    def _scan(self) -> None:
        for kind_dir in sorted(p for p in self.root.glob("*") if p.is_dir()):
            for folder in sorted(p for p in kind_dir.glob("*") if p.is_dir()):
                label = f"{kind_dir.name}/{folder.name}"
                try:
                    layout = self._load(kind_dir.name, folder)
                except RenderError as exc:
                    self.errors[label] = exc.user_message
                    continue
                self.layouts[(layout.manifest.kind, layout.manifest.id)] = layout

    @staticmethod
    def _load(kind: str, folder: Path) -> Layout:
        name = f"{kind}/{folder.name}"
        manifest_path = folder / "manifest.json"
        for required in (manifest_path, folder / LAYOUT_FILE, folder / STYLE_FILE):
            if not required.is_file():
                raise RenderError(f"Layout {name} is missing {required.name}.")
        try:
            manifest = Manifest.model_validate(
                json.loads(manifest_path.read_text(encoding="utf-8"))
            )
        except (ValueError, ValidationError) as exc:
            raise RenderError(
                f"Layout {name} has an invalid manifest.json: {str(exc).splitlines()[0]}",
                detail=str(exc)[:500],
            ) from exc
        if manifest.id != folder.name or manifest.kind != kind:
            raise RenderError(f"Layout {name}: manifest id and kind must match the folder.")
        return Layout(manifest, folder)

    def list(self, kind: Kind) -> list[Manifest]:
        return [lay.manifest for (k, _), lay in sorted(self.layouts.items()) if k == kind]

    def get(self, kind: Kind, layout_id: str) -> Layout:
        try:
            return self.layouts[(kind, layout_id)]
        except KeyError:
            known = ", ".join(m.id for m in self.list(kind)) or "none"
            raise RenderError(
                f"There is no {kind} layout '{layout_id}'. Available: {known}."
            ) from None


def _data_uri(path: Path, mime: str) -> str:
    return f"data:{mime};base64,{base64.b64encode(path.read_bytes()).decode('ascii')}"


@lru_cache
def font_face_css(family: str) -> str:
    """@font-face rules with the fonts embedded as data URIs, so no file access is needed."""
    rules = []
    for face in document_faces(family):
        rules.append(
            f"@font-face {{ font-family: '{family}'; font-weight: {face.weight}; "
            f"font-style: {face.style}; src: url({_data_uri(face.path, 'font/ttf')}) format('truetype'); }}"
        )
    return "\n".join(rules)


def image_data_uri(path: Path) -> str:
    mime = {
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".webp": "image/webp",
    }.get(path.suffix.lower())
    if mime is None:
        raise RenderError("Only PNG, JPEG and WebP images can be placed in a document.")
    return _data_uri(path, mime)


def render_html(layout: Layout, context: dict[str, Any]) -> str:
    """Render the layout. Unknown variables are errors, and user text is always escaped."""
    env = Environment(
        loader=FileSystemLoader(str(layout.path)),
        autoescape=True,
        undefined=StrictUndefined,
        trim_blocks=True,
        lstrip_blocks=True,
    )
    m = layout.manifest
    base = {
        "manifest": m,
        "css": layout.css,
        "font_css": font_face_css(m.font.family),
        "font_pt": context.get("font_pt", m.font.size_pt),
    }
    try:
        return env.get_template(LAYOUT_FILE).render(**{**base, **context})
    except TemplateError as exc:
        raise RenderError(
            f"Layout {m.kind}/{m.id} could not be rendered: {exc}", detail=str(exc)
        ) from exc
