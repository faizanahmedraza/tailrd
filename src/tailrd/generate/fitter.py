"""Page fit loop: shrink the font a little, then drop the least relevant content, never silently."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Generic, TypeVar

from tailrd.errors import LayoutFitError
from tailrd.models.documents import CvContent
from tailrd.render.pdf import analyse_pdf, last_page_fill

T = TypeVar("T")
MIN_JOBS_KEPT = 2
SPILL_LINES = 8  # a last page with this few lines is a spill, not a real page
MIN_SPACING = 1.1


@dataclass
class FitResult(Generic[T]):
    pdf: bytes
    content: T
    font_pt: float
    pages: int
    dropped: list[str] = field(default_factory=list)
    spacing: float | None = None  # set when the line spacing was tightened (or loosened) to fit
    gap_mm: float = 0.0  # extra space between sections and entries added to use the page


def _start_key(start: str | None) -> str:
    return start or ""


def drop_one(cv: CvContent) -> tuple[CvContent, str] | None:
    """Remove the least valuable piece of content. Returns the new CV and what was removed."""
    new = cv.model_copy(deep=True)

    def section(key: str):  # type: ignore[no-untyped-def]
        return next((s for s in new.sections if s.key == key), None)

    interests = section("interests")
    if interests is not None:
        new.sections.remove(interests)
        return new, "interests"

    projects = section("projects")
    if projects is not None and projects.items:
        worst = min(projects.items, key=lambda i: i.relevance)
        projects.items.remove(worst)
        if not projects.items:
            new.sections.remove(projects)
        return new, f"project: {worst.title}"

    experience = section("experience")
    if experience is not None:
        multi = [i for i in experience.items if len(i.bullets) > 1]
        if multi:
            target = min(multi, key=lambda i: (i.relevance, _start_key(i.start)))
            target.bullets.pop()
            if target.bullet_sources:
                target.bullet_sources.pop()
            return new, f"bullet at {target.subtitle or target.title}"

    certs = section("certifications")
    if certs is not None and certs.items:
        removed = certs.items.pop()
        if not certs.items:
            new.sections.remove(certs)
        return new, f"certificate: {removed.title}"

    if experience is not None and len(experience.items) > MIN_JOBS_KEPT:
        worst_job = min(experience.items, key=lambda i: (i.relevance, _start_key(i.start)))
        experience.items.remove(worst_job)
        return new, f"job: {worst_job.subtitle or worst_job.title}"
    return None


def fill_page(
    render: Callable[[CvContent, float, float, float], bytes],
    fit: FitResult[CvContent],
    *,
    spacing: float,
    max_font_pt: float,
    target: float = 0.88,
    max_spacing: float = 1.5,
    max_gap_mm: float = 3.0,
    max_steps: int = 12,
) -> FitResult[CvContent]:
    """Use a half-empty last page gently: a little more air between sections and lines and a
    slightly larger font, one small step each in turn, as long as the page count stays the same."""
    best = fit
    size, line, gap = fit.font_pt, fit.spacing or spacing, fit.gap_mm
    fill = last_page_fill(fit.pdf)
    for turn in range(max_steps):
        knob = turn % 3
        next_size, next_line, next_gap = size, line, gap
        if knob == 0 and gap + 0.5 <= max_gap_mm + 1e-9:
            next_gap = round(gap + 0.5, 2)
        elif knob == 1 and line + 0.05 <= max_spacing + 1e-9:
            next_line = round(line + 0.05, 2)
        elif knob == 2 and size + 0.25 <= max_font_pt + 1e-9:
            next_size = round(size + 0.25, 2)
        else:
            continue
        if fill >= target:
            break
        pdf = render(fit.content, next_size, next_line, next_gap)
        if analyse_pdf(pdf).pages != fit.pages:
            break
        size, line, gap, fill = next_size, next_line, next_gap, last_page_fill(pdf)
        best = FitResult(pdf, fit.content, size, fit.pages, fit.dropped, line, gap)
    return best


def fit_pages(
    render: Callable[[T, float], bytes],
    content: T,
    *,
    target_pages: int,
    font_pt: float,
    min_pt: float,
    drop: Callable[[T], tuple[T, str] | None] | None = None,
    step: float = 0.25,
    allow_overflow: bool = False,
    error_hint: str = "Shorten your summary or remove older entries from your profile and try again.",
    render_spaced: Callable[[T, float, float], bytes] | None = None,
    spacing: float | None = None,
    min_spacing: float = MIN_SPACING,
    spacing_step: float = 0.05,
) -> FitResult[T]:
    """Render until the document fits. The font shrinks (down to the layout's minimum) and, when
    `render_spaced` is given, the line spacing tightens, one small step each in turn so neither
    becomes extreme. Only then does content get dropped.

    With `allow_overflow` the normal-size attempt is returned (more pages) instead of raising.
    """
    size = font_pt
    gap = spacing if render_spaced is not None else None
    font_turn = True
    dropped: list[str] = []

    def tightened() -> float | None:
        return gap if gap is not None and spacing is not None and gap < spacing else None

    while True:
        tight = tightened()
        pdf = (
            render_spaced(content, size, tight)
            if tight is not None and render_spaced
            else render(content, size)
        )
        pages = analyse_pdf(pdf).pages
        if pages <= target_pages:
            return FitResult(pdf, content, size, pages, dropped, tight)
        can_font = size - step >= min_pt - 1e-9
        can_gap = gap is not None and gap - spacing_step >= min_spacing - 1e-9
        if can_font and (font_turn or not can_gap):
            size = round(size - step, 2)
            font_turn = False
            continue
        if can_gap and gap is not None:
            gap = round(gap - spacing_step, 2)
            font_turn = True
            continue
        step_result = drop(content) if drop else None
        if step_result is None:
            if allow_overflow:  # a second page at the normal size reads better than a tiny font
                pdf = render(content, font_pt)
                return FitResult(pdf, content, font_pt, analyse_pdf(pdf).pages, dropped)
            tail = f" Already removed: {', '.join(dropped)}." if dropped else ""
            raise LayoutFitError(
                f"The content does not fit on {target_pages} page(s) even at {min_pt:g} pt.{tail} "
                f"{error_hint}",
                detail=f"pages={pages} size={size}",
            )
        content, what = step_result
        dropped.append(what)
