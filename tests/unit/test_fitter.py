from datetime import date
from pathlib import Path

import pytest

from tailrd.errors import LayoutFitError
from tailrd.generate.fitter import drop_one, fit_pages
from tailrd.models.documents import ApplicationOptions, CvContent, CvItem, CvSection
from tailrd.profile.rules import parse_with_rules
from tailrd.render.chromium import ChromiumRenderer
from tailrd.render.context import Assets, cv_context
from tailrd.render.engine import TemplateRegistry, render_html

FIXTURES = Path(__file__).parent.parent / "fixtures"
PROFILE = parse_with_rules((FIXTURES / "cv_de.txt").read_text(encoding="utf-8"))
LAYOUT = TemplateRegistry(FIXTURES / "templates").get("cv", "mini")
OPTIONS = ApplicationOptions(
    language="en",
    layout="mini",
    include_photo=False,
    include_signature=False,
    place="Munich",
    date=date(2026, 11, 7),
)
BULLET = (
    "Built and maintained reporting pipelines that combine several source systems into one model for managers, "
    "and trained the regional teams to read the weekly dashboards without help from the data team."
)


def job(n: int, relevance: float, bullets: int) -> CvItem:
    return CvItem(
        title=f"Role {n}", subtitle=f"Company {n}", start=f"{2025 - n}-01", end=f"{2025 - n}-12",
        bullets=[f"{BULLET} ({n}.{i})" for i in range(bullets)], bullet_sources=[[f"exp-{n}.b{i + 1}"] for i in range(bullets)],
        relevance=relevance,
    )  # fmt: skip


def long_cv(jobs: int = 6, bullets: int = 4) -> CvContent:
    return CvContent(
        language="en",
        summary="Analyst.",
        sections=[
            CvSection(key="experience", items=[job(n, 1.0 - n / 10, bullets) for n in range(1, jobs + 1)]),
            CvSection(key="projects", items=[CvItem(title="Low project", relevance=0.1), CvItem(title="High project", relevance=0.9)]),
            CvSection(key="certifications", items=[CvItem(title="Cert A"), CvItem(title="Cert B")]),
            CvSection(key="interests", items=[CvItem(text="Chess")]),
        ],
    )  # fmt: skip


def test_drop_order_is_interests_projects_bullets_certificates_jobs() -> None:
    cv = long_cv(jobs=3, bullets=2)
    removed = []
    while (step := drop_one(cv)) is not None:
        cv, what = step
        removed.append(what)
    assert removed[:3] == ["interests", "project: Low project", "project: High project"]
    assert removed[3:6] == ["bullet at Company 3", "bullet at Company 2", "bullet at Company 1"]
    assert removed[6:8] == ["certificate: Cert B", "certificate: Cert A"]
    assert removed[8:] == ["job: Company 3"]  # two jobs are always kept
    assert [i.subtitle for i in cv.sections[0].items] == ["Company 1", "Company 2"]
    assert all(len(i.bullets) == 1 for i in cv.sections[0].items)
    assert all(len(i.bullets) == len(i.bullet_sources) for i in cv.sections[0].items)


def test_drop_does_not_change_the_original() -> None:
    cv = long_cv()
    drop_one(cv)
    assert any(s.key == "interests" for s in cv.sections)


@pytest.fixture(scope="module")
def renderer():  # type: ignore[no-untyped-def]
    with ChromiumRenderer() as r:
        yield r


def renderer_fn(r: ChromiumRenderer):  # type: ignore[no-untyped-def]
    def render(cv: CvContent, font_pt: float) -> bytes:
        return r.render(
            render_html(LAYOUT, cv_context(LAYOUT, cv, PROFILE, OPTIONS, Assets(), font_pt=font_pt))
        )

    return render


def test_short_cv_is_untouched(renderer) -> None:  # type: ignore[no-untyped-def]
    cv = long_cv(jobs=2, bullets=2)
    res = fit_pages(renderer_fn(renderer), cv, target_pages=1, font_pt=10, min_pt=9, drop=drop_one)
    assert res.pages == 1 and res.font_pt == 10 and res.dropped == []


def test_long_cv_shrinks_font_first_then_drops_least_relevant(renderer) -> None:  # type: ignore[no-untyped-def]
    cv = long_cv(jobs=8, bullets=4)
    res = fit_pages(renderer_fn(renderer), cv, target_pages=1, font_pt=10, min_pt=9, drop=drop_one)
    assert res.pages == 1
    assert res.font_pt == 9  # the layout minimum was reached before anything was dropped
    assert res.dropped and res.dropped[0] == "interests"
    assert all(
        d.startswith(("interests", "project", "bullet", "certificate", "job")) for d in res.dropped
    )
    kept = [i.subtitle for i in res.content.sections[0].items]
    assert kept[0] == "Company 1"  # the most relevant job always survives


def test_two_page_target_keeps_more(renderer) -> None:  # type: ignore[no-untyped-def]
    cv = long_cv(jobs=8, bullets=4)
    one = fit_pages(renderer_fn(renderer), cv, target_pages=1, font_pt=10, min_pt=9, drop=drop_one)
    two = fit_pages(renderer_fn(renderer), cv, target_pages=2, font_pt=10, min_pt=9, drop=drop_one)
    assert len(two.dropped) < len(one.dropped) and two.pages <= 2


def test_undroppable_overflow_raises_a_clear_error(renderer) -> None:  # type: ignore[no-untyped-def]
    cv = CvContent(
        language="en",
        summary="word " * 3000,
        sections=[CvSection(key="experience", items=[job(1, 1.0, 1)])],
    )
    with pytest.raises(LayoutFitError, match="does not fit on 1 page"):
        fit_pages(renderer_fn(renderer), cv, target_pages=1, font_pt=10, min_pt=9, drop=drop_one)


def test_error_names_the_profile_hint(renderer) -> None:  # type: ignore[no-untyped-def]
    cv = CvContent(
        language="en",
        summary="word " * 3000,
        sections=[CvSection(key="experience", items=[job(1, 1.0, 1)])],
    )
    with pytest.raises(LayoutFitError, match="edit your profile"):
        fit_pages(
            renderer_fn(renderer), cv, target_pages=1, font_pt=10, min_pt=9, drop=drop_one,
            error_hint="Please edit your profile.",
        )  # fmt: skip


def test_overflow_is_allowed_and_keeps_the_normal_font(renderer) -> None:  # type: ignore[no-untyped-def]
    cv = CvContent(
        language="en",
        summary="word " * 3000,
        sections=[CvSection(key="experience", items=[job(1, 1.0, 1)])],
    )
    res = fit_pages(
        renderer_fn(renderer), cv, target_pages=1, font_pt=10, min_pt=9, allow_overflow=True
    )
    assert res.pages > 1 and res.font_pt == 10 and res.dropped == []


def spaced_fn(r: ChromiumRenderer):  # type: ignore[no-untyped-def]
    def render(cv: CvContent, font_pt: float, spacing: float | None = None) -> bytes:
        ctx = cv_context(
            LAYOUT, cv, PROFILE, OPTIONS, Assets(), font_pt=font_pt, line_spacing=spacing
        )
        return r.render(render_html(LAYOUT, ctx))

    return render


def test_a_small_spill_is_absorbed_by_tighter_spacing(renderer) -> None:  # type: ignore[no-untyped-def]
    from tailrd.generate.fitter import SPILL_LINES
    from tailrd.render.pdf import analyse_pdf

    render = spaced_fn(renderer)
    for jobs in range(2, 9):
        for bullets in (1, 2, 3, 4):
            cv = long_cv(jobs, bullets)
            plain = fit_pages(render, cv, target_pages=1, font_pt=10, min_pt=9, allow_overflow=True)
            if plain.pages == 2 and analyse_pdf(plain.pdf).last_page_lines <= SPILL_LINES:
                fitted = fit_pages(
                    render, cv, target_pages=1, font_pt=10, min_pt=9, allow_overflow=True,
                    render_spaced=render, spacing=1.3,
                )  # fmt: skip
                assert fitted.pages == 1 and fitted.spacing is not None and fitted.spacing < 1.3
                assert fitted.font_pt >= 9 and fitted.spacing >= 1.1
                return
    pytest.skip("no sample was a small spill on this machine's fonts")


def test_spacing_is_left_alone_when_the_font_is_enough(renderer) -> None:  # type: ignore[no-untyped-def]
    render = spaced_fn(renderer)
    res = fit_pages(
        render, long_cv(jobs=2, bullets=2), target_pages=1, font_pt=10, min_pt=9,
        render_spaced=render, spacing=1.3,
    )  # fmt: skip
    assert res.pages == 1 and res.spacing is None


def filling_fn(r: ChromiumRenderer):  # type: ignore[no-untyped-def]
    def render(
        cv: CvContent, font_pt: float, spacing: float | None = None, gap: float = 0.0
    ) -> bytes:
        ctx = cv_context(
            LAYOUT, cv, PROFILE, OPTIONS, Assets(), font_pt=font_pt, line_spacing=spacing,
            gap_extra=gap,
        )  # fmt: skip
        return r.render(render_html(LAYOUT, ctx))

    return render


def test_a_half_empty_page_is_used_gently_and_stays_one_page(renderer) -> None:  # type: ignore[no-untyped-def]
    from tailrd.generate.fitter import fill_page
    from tailrd.render.pdf import analyse_pdf, last_page_fill

    render = filling_fn(renderer)
    first = fit_pages(render, long_cv(jobs=2, bullets=1), target_pages=1, font_pt=10, min_pt=9)
    filled = fill_page(render, first, spacing=1.3, max_font_pt=11)
    assert analyse_pdf(filled.pdf).pages == 1 and filled.pages == 1
    assert last_page_fill(filled.pdf) > last_page_fill(first.pdf)
    assert filled.font_pt <= 11 and (filled.spacing or 1.3) <= 1.5 and filled.gap_mm <= 3.0
    assert filled.font_pt > 10 or (filled.spacing or 1.3) > 1.3 or filled.gap_mm > 0


def test_a_full_page_is_left_as_it_is(renderer) -> None:  # type: ignore[no-untyped-def]
    from tailrd.generate.fitter import fill_page
    from tailrd.render.pdf import last_page_fill

    render = filling_fn(renderer)
    full = fit_pages(
        render, long_cv(jobs=8, bullets=4), target_pages=1, font_pt=10, min_pt=9, drop=drop_one
    )
    if last_page_fill(full.pdf) < 0.88:
        pytest.skip("this machine's fonts leave the page less full")
    again = fill_page(render, full, spacing=1.3, max_font_pt=11)
    assert again is full
