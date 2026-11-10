"""HTML to readable text, plus schema.org JobPosting data when a page provides it."""

from __future__ import annotations

import json
import re
from html.parser import HTMLParser
from typing import Any

_SKIP = {"script", "style", "noscript", "svg", "nav", "footer", "aside", "form", "template"}
_BLOCK = {
    "p", "div", "br", "li", "h1", "h2", "h3", "h4", "h5", "h6", "tr", "section", "article",
    "ul", "ol", "table", "header", "main",
}  # fmt: skip
_LD_JSON = re.compile(
    r'<script[^>]*type=["\']application/ld\+json["\'][^>]*>(.*?)</script>',
    re.DOTALL | re.IGNORECASE,
)


class _TextParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skip_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in _SKIP:
            self._skip_depth += 1
        elif not self._skip_depth and tag in _BLOCK:
            self.parts.append("\n- " if tag == "li" else "\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in _SKIP:
            self._skip_depth = max(0, self._skip_depth - 1)
        elif not self._skip_depth and tag in _BLOCK:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self._skip_depth:
            self.parts.append(data)


def html_to_text(html: str) -> str:
    parser = _TextParser()
    parser.feed(html)
    text = "".join(parser.parts)
    text = re.sub(r"[ \t\xa0]+", " ", text)
    text = re.sub(r" ?\n ?", "\n", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def _flatten(value: Any) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        return ", ".join(filter(None, (_flatten(v) for v in value)))
    if isinstance(value, dict):
        for key in ("name", "value", "addressLocality", "@id"):
            if key in value:
                return _flatten(value[key])
        if "address" in value:
            return _flatten(value["address"])
    return ""


def _find_jobposting(node: Any) -> dict[str, Any] | None:
    if isinstance(node, list):
        for item in node:
            if found := _find_jobposting(item):
                return found
    elif isinstance(node, dict):
        kind = node.get("@type")
        if kind == "JobPosting" or (isinstance(kind, list) and "JobPosting" in kind):
            return node
        return _find_jobposting(node.get("@graph"))
    return None


def extract_jobposting(html: str) -> str:
    """Key fields of a schema.org JobPosting as text, or an empty string."""
    for raw in _LD_JSON.findall(html):
        try:
            posting = _find_jobposting(json.loads(raw))
        except ValueError:
            continue
        if posting is None:
            continue
        fields = {
            "Job title": posting.get("title"),
            "Company": posting.get("hiringOrganization"),
            "Location": posting.get("jobLocation"),
            "Job ID": posting.get("identifier"),
            "Employment type": posting.get("employmentType"),
        }
        lines = [f"{label}: {_flatten(v)}" for label, v in fields.items() if _flatten(v)]
        description = posting.get("description")
        if isinstance(description, str) and description.strip():
            lines.append(html_to_text(description))
        return "\n".join(lines)
    return ""
