"""HTML to readable text, plus schema.org JobPosting data when a page provides it."""

from __future__ import annotations

import json
import re
from collections import Counter
from html.parser import HTMLParser
from typing import Any

_SKIP = {"script", "style", "noscript", "svg", "nav", "footer", "aside", "form", "template"}
_BLOCK = {
    "p", "div", "br", "li", "h1", "h2", "h3", "h4", "h5", "h6", "tr", "section", "article",
    "ul", "ol", "table", "header", "main",
}  # fmt: skip
_VOID = {
    "area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track",
    "wbr",
}  # fmt: skip
# shortcut: inline styles only, text hidden by a stylesheet stays. opacity:0 stays too: many career
# pages fade their real text in. Extend when a trap of that kind turns up.
_HIDDEN_STYLE = re.compile(
    r"(?:^|;)(?:display:none|visibility:hidden|color:transparent|"
    r"(?:left|top|text-indent|margin-left):-\d{4,})"
)
_FONT_SIZE = re.compile(r"(?:^|;)font-size:([\d.]+)")
_COLOR = re.compile(r"(?:^|;)color:([^;!]+)")
_BACKGROUND = re.compile(r"(?:^|;)background(?:-color)?:([^;!]+)")
MIN_HIDDEN_CHARS = 200  # less is usually a label for screen readers or a "Loading" line
HIDDEN_NOTE = "[Tailrd: text that is hidden on the page was left out]"
_UUID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", re.IGNORECASE)
_LD_JSON = re.compile(
    r'<script[^>]*type=["\']application/ld\+json["\'][^>]*>(.*?)</script>',
    re.DOTALL | re.IGNORECASE,
)


class _TextParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.hidden: list[str] = []
        self._skip_depth = 0
        # Open tags as (tag, hidden, tiny). Hidden and tiny text is inherited, and a tag inside can
        # set a readable font size again.
        self._open: list[tuple[str, bool, bool]] = []
        self._count: Counter[str] = Counter()

    def _pop(self) -> None:
        self._count[self._open.pop()[0]] -= 1

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in _SKIP:
            self._skip_depth += 1
        elif not self._skip_depth and tag in _BLOCK:
            self.parts.append("\n- " if tag == "li" else "\n")
        if tag in _VOID:
            return
        # </p> and </li> may be left out; the next block or list item ends them.
        top = self._open[-1][0] if self._open else ""
        if (top == "p" and tag in _BLOCK) or top == tag == "li":
            self._pop()
        _, hidden, tiny = self._open[-1] if self._open else ("", False, False)
        values = dict(attrs)
        style = re.sub(r"/\*.*?\*/|\s", "", values.get("style") or "").lower()
        if size := _FONT_SIZE.search(style):
            tiny = size.group(1).strip("0.") == ""
        if tag not in ("html", "body"):  # some pages hide the whole body until it has loaded
            color, back = _COLOR.search(style), _BACKGROUND.search(style)
            hidden = (
                hidden
                or "hidden" in values
                or bool(_HIDDEN_STYLE.search(style))
                or bool(color and back and color.group(1) == back.group(1))
            )
        self._open.append((tag, hidden, tiny))
        self._count[tag] += 1

    def handle_endtag(self, tag: str) -> None:
        if tag in _SKIP:
            self._skip_depth = max(0, self._skip_depth - 1)
        elif not self._skip_depth and tag in _BLOCK:
            self.parts.append("\n")
        if self._count[tag]:
            while self._open[-1][0] != tag:
                self._pop()
            self._pop()

    def handle_data(self, data: str) -> None:
        if self._skip_depth:
            return
        unseen = bool(self._open) and (self._open[-1][1] or self._open[-1][2])
        (self.hidden if unseen else self.parts).append(data)


def has_hidden_text(html: str) -> bool:
    """Whether html_to_text leaves out enough hidden text that the person should know."""
    parser = _TextParser()
    parser.feed(html)
    return len(" ".join("".join(parser.hidden).split())) >= MIN_HIDDEN_CHARS


def html_to_text(html: str, *, keep_hidden: bool = False) -> str:
    """Readable text. What a visitor cannot see is left out, because in a posting it can be a trap
    for AI tools; `keep_hidden` is for mail, which never goes to an AI."""
    parser = _TextParser()
    if keep_hidden:
        parser.hidden = parser.parts
    parser.feed(html)
    text = "".join(parser.parts)
    text = re.sub(r"[ \t\xa0]+", " ", text)
    text = re.sub(r" ?\n ?", "\n", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def flatten_ld(value: Any) -> str:
    """A JSON-LD value (string, list or nested object) as plain text."""
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        return ", ".join(filter(None, (flatten_ld(v) for v in value)))
    if isinstance(value, dict):
        for key in ("name", "value", "addressLocality", "@id"):
            if key in value:
                return flatten_ld(value[key])
        if "address" in value:
            return flatten_ld(value["address"])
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


def find_jobposting(html: str) -> dict[str, Any] | None:
    """The first schema.org JobPosting object on the page, or None."""
    for raw in _LD_JSON.findall(html):
        try:
            posting = _find_jobposting(json.loads(raw))
        except ValueError:
            continue
        if posting is not None:
            return posting
    return None


def _job_reference(identifier: Any) -> str:
    """The employer's reference number. A PropertyValue's `name` is the company, not the number,
    and a UUID or a link is the job board's internal id, which means nothing in a letter."""
    if isinstance(identifier, list):
        identifier = identifier[0] if identifier else None
    if isinstance(identifier, dict):
        identifier = identifier.get("value")
    ref = flatten_ld(identifier)
    return "" if _UUID.fullmatch(ref) or "://" in ref else ref


def extract_jobposting(html: str) -> str:
    """Key fields of a schema.org JobPosting as text, or an empty string."""
    posting = find_jobposting(html)
    if posting is None:
        return ""
    fields = {
        "Job title": posting.get("title"),
        "Company": posting.get("hiringOrganization"),
        "Location": posting.get("jobLocation"),
        "Job ID": _job_reference(posting.get("identifier")),
        "Employment type": posting.get("employmentType"),
    }
    lines = [f"{label}: {flatten_ld(v)}" for label, v in fields.items() if flatten_ld(v)]
    description = posting.get("description")
    if isinstance(description, str) and description.strip():
        lines.append(html_to_text(description))
    return "\n".join(lines)
