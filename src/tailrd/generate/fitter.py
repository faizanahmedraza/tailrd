"""Page fit loop: shrink the font a little, then drop the least relevant content, never silently."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Generic, TypeVar

from tailrd.errors import LayoutFitError
from tailrd.models.documents import CvContent
from tailrd.render.pdf import analyse_pdf

T = TypeVar("T")
MIN_JOBS_KEPT = 2


@dataclass
class FitResult(Generic[T]):
    pdf: bytes
    content: T
    font_pt: float
    pages: int
    dropped: list[str] = field(default_factory=list)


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
) -> FitResult[T]:
    """Render until the document fits. Order: smaller font down to the layout's minimum, then drops.

    With `allow_overflow` the smallest attempt is returned (more pages) instead of raising.
    """
    size = font_pt
    dropped: list[str] = []
    while True:
        pdf = render(content, size)
        pages = analyse_pdf(pdf).pages
        if pages <= target_pages:
            return FitResult(pdf, content, size, pages, dropped)
        if size - step >= min_pt - 1e-9:
            size = round(size - step, 2)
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
