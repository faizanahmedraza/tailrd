"""Build the analysis report and write it as analysis.md."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from tailrd.llm.prompt_loader import load_prompt
from tailrd.models.analysis import Analysis
from tailrd.models.documents import CvContent, Lang
from tailrd.models.jd import JobDescription
from tailrd.models.profile import Profile
from tailrd.render.manifest import Manifest
from tailrd.render.pdf import PdfReport
from tailrd.scoring.ats import AtsDetail, AtsInputs, score_ats
from tailrd.scoring.interview import DISCLAIMER, interview_chance, keyword_match
from tailrd.scoring.nextsteps import next_steps
from tailrd.scoring.prep import build_prep
from tailrd.scoring.recommendation import find_blockers, find_unconfirmed, recommend
from tailrd.tracker.replies import PastResults


@dataclass
class ReportInput:
    profile: Profile
    jd: JobDescription
    lang: Lang
    cv: CvContent  # the final CV after any fitting
    pdf: PdfReport
    manifest: Manifest
    answers: dict[str, str]
    known_gaps: set[str]
    today: date
    provider: str = "none"
    is_local: bool = True
    writer: str = "rules"  # llm | rules
    warnings: list[str] = field(default_factory=list)
    replaced: list[str] = field(default_factory=list)
    changes: list[tuple[str, str]] = field(default_factory=list)
    past: PastResults = field(default_factory=PastResults)  # from the tracker


def build_analysis(inp: ReportInput) -> tuple[Analysis, AtsDetail]:
    detail = score_ats(
        AtsInputs(
            inp.profile, inp.jd, inp.cv, inp.pdf, inp.manifest, inp.lang, inp.today, inp.answers
        )
    )
    blockers = find_blockers(inp.profile, inp.jd, inp.answers)
    unconfirmed = find_unconfirmed(inp.profile, inp.jd, inp.answers, inp.today)
    label, reasons = recommend(detail, blockers, inp.jd, unconfirmed)
    match, band = keyword_match(detail, blockers)
    chance, note = interview_chance(inp.past)
    analysis = Analysis(
        ats=detail.report,
        recommendation=label,
        reasons=reasons,
        keyword_match=match,
        keyword_match_range=band,
        interview_chance=chance,
        interview_note=note,
        next_steps=next_steps(inp.jd, detail, blockers, inp.today),
        prep=build_prep(inp.profile, inp.jd, detail, inp.known_gaps, inp.lang),
    )
    return analysis, detail


def _bullets(items: list[str]) -> list[str]:
    return [f"- {i}" for i in items] or ["- none"]


def render_markdown(inp: ReportInput, analysis: Analysis, detail: AtsDetail) -> str:
    a, jd = analysis, inp.jd
    maxima = {"keywords": 45, "structure": 20, "formatting": 15, "experience_fit": 20}
    names = {
        "keywords": "Keywords",
        "structure": "Section structure",
        "formatting": "Formatting",
        "experience_fit": "Seniority and experience fit",
    }
    lo, hi = a.keyword_match_range
    on_cv = [i.text for s in inp.cv.sections if s.key == "skills" for i in s.items]
    lines = [
        f"# Analysis: {jd.role_title} at {jd.company}",
        "",
        f"Reference: {jd.job_id}{' (generated)' if jd.job_id_generated else ''} | Language: {inp.lang.upper()} | "
        f"Layout: {inp.manifest.id} | Created: {inp.today.isoformat()}",
        "",
        "## Summary",
        "",
        f"- Apply recommendation: **{a.recommendation}**",
        f"- ATS score: **{a.ats.score} / 100**",
        f"- Keyword match: **{a.keyword_match}** ({lo} to {hi} percent, an estimate)",
        f"- Interview chance: **{a.interview_chance}**",
        "",
        "## Apply recommendation",
        "",
        *_bullets(a.reasons),
        "",
        f"## ATS score: {a.ats.score} / 100",
        "",
        "| Part | Points | Maximum |",
        "|------|-------:|--------:|",
        *[f"| {names[k]} | {v} | {maxima[k]} |" for k, v in a.ats.breakdown.items()],
        "",
        f"Matched keywords: {', '.join(a.ats.matched) or 'none'}",
        "",
        f"Missing keywords: {', '.join(a.ats.missing) or 'none'}",
        "",
        f"Covered by your profile (other wording or not on this CV): {', '.join(a.ats.covered) or 'none'}",
        "",
        f"Skills on this CV: {'; '.join(on_cv) or 'none'}",
        "",
        "Findings:",
        *_bullets(detail.notes),
        "",
        "## Interview chance",
        "",
        f"**{a.interview_chance[:1].upper()}{a.interview_chance[1:]}**. {a.interview_note}",
        "",
        "## Next steps",
        "",
        *[
            f"- [ ] {s.text}" + (f" (by {s.due.isoformat()})" if s.due else "")
            for s in a.next_steps
        ],
        "",
        "## Interview preparation",
        "",
        "### Technical topics",
        *_bullets(a.prep.technical_topics),
        "",
        "### Likely behavioral questions (STAR)",
        *(
            [f"- {h.question}\n  - Use: [{h.source_id}] {h.hint}" for h in a.prep.behavioral]
            or ["- none"]
        ),
        "",
        "### Company research",
        *_bullets(a.prep.company_research),
        "",
        "### Questions to ask",
        *_bullets(a.prep.questions_to_ask),
        "",
        "### Gaps to address honestly",
        *_bullets(a.prep.gaps_to_address),
        "",
        "## How the documents were made",
        "",
        f"- Writing: {'AI model (' + inp.provider + (', runs on this computer' if inp.is_local else ', remote') + ')' if inp.writer == 'llm' else 'your own wording, no AI model'}",
        "- Sent to the AI model: the job text, your work history, education, skills and confirmed answers. "
        "Never sent: photo, signature, name, contact details, birth data, nationality, marital status.",
        f"- Prompts: cv_write v{load_prompt('cv_write').version}, letter_write v{load_prompt('letter_write').version}, "
        f"jd_extract v{load_prompt('jd_extract').version}",
        f"- Every number, tool and name in the CV was checked against your facts; {len(inp.replaced)} lines were replaced by your original wording.",
    ]
    if inp.changes:
        lines += [
            "- Wording changes by the style check:",
            *[f"  - {b!r} became {c!r}" for b, c in inp.changes],
        ]
    if inp.warnings:
        lines += ["", "### Notes", *_bullets(inp.warnings)]
    lines += ["", f"> {DISCLAIMER}", ""]
    return "\n".join(lines)
