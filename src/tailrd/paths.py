"""Filesystem locations of bundled resources."""

from __future__ import annotations

from pathlib import Path

# src/tailrd/paths.py -> src/
SRC_DIR = Path(__file__).resolve().parents[1]
DOC_TEMPLATES_DIR = SRC_DIR / "templates"
WEB_DIR = SRC_DIR / "web"
WEB_TEMPLATES_DIR = WEB_DIR / "templates"
WEB_STATIC_DIR = WEB_DIR / "static"
FONTS_DIR = SRC_DIR / "assets" / "fonts"
HUMANIZER_DIR = SRC_DIR / "assets" / "humanizer"
PREVIEW_DIR = SRC_DIR / "assets" / "preview"
RAG_EVAL_DIR = SRC_DIR / "assets" / "rag_eval"
SAMPLES_DIR = SRC_DIR.parent / "samples"  # next to src/ in a source checkout
