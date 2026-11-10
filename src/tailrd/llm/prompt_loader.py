"""Versioned prompt files in llm/prompts/*.md. First line: <!-- version: N -->."""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

PROMPTS_DIR = Path(__file__).parent / "prompts"
_VERSION = re.compile(r"^<!--\s*version:\s*(\d+)\s*-->\s*\n")


@dataclass(frozen=True)
class Prompt:
    name: str
    version: int
    text: str


@lru_cache
def load_prompt(name: str) -> Prompt:
    raw = (PROMPTS_DIR / f"{name}.md").read_text(encoding="utf-8")
    m = _VERSION.match(raw)
    return Prompt(name, int(m[1]) if m else 0, raw[m.end() :] if m else raw)
