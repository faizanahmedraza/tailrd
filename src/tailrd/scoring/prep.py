"""Interview preparation: short bullets built from the posting and the candidate's own history."""

from __future__ import annotations

import re

from tailrd.models.analysis import InterviewPrep, StarHook
from tailrd.models.documents import Lang
from tailrd.models.jd import JobDescription
from tailrd.models.profile import Profile
from tailrd.scoring.ats import AtsDetail, Term, term_matches

MAX_TECHNICAL = 6
MAX_GAPS = 5

BEHAVIORAL: dict[Lang, list[tuple[str, str]]] = {
    "en": [
        ("Tell me about a time you made a process faster or better.", r"cut|reduc|automat|improv|faster|speed|saved|streamlin|optimi"),
        ("Describe a project where you worked with people outside your own team.", r"manager|stakeholder|client|customer|store|colleague|team|forecast"),
        ("Tell me about a technical problem you solved.", r"built|develop|migrat|fix|debug|design|implement|combined|model|pipeline"),
        ("Tell me about a time you had to learn something new quickly.", r"learn|introduc|new|first|started|set up"),
    ],
    "de": [
        ("Erzählen Sie von einer Situation, in der Sie einen Ablauf schneller oder besser gemacht haben.", r"reduz|automat|verbess|schneller|optimier|eingeführt|einführung|gespart"),
        ("Beschreiben Sie ein Projekt, bei dem Sie mit Menschen außerhalb Ihres Teams zusammengearbeitet haben.", r"kunde|fachbereich|produkt|team|zusammen|frontend|stakeholder"),
        ("Erzählen Sie von einem technischen Problem, das Sie gelöst haben.", r"entwickl|schnittstelle|abfrage|migrier|fehler|aufbau|implementier|pflege"),
        ("Erzählen Sie von einer Situation, in der Sie sich schnell in etwas Neues einarbeiten mussten.", r"einführung|neu|eingeführt|aufgebaut|erstmals|einarbeit"),
    ],
}  # fmt: skip
ASK: dict[Lang, list[str]] = {
    "en": [
        "What would success look like in the first 90 days?",
        "How is the team organised, and who would I work with most closely?",
        "Which part of {topic} is the hardest for the team right now?",
        "How are priorities decided when several stakeholders ask for work at once?",
    ],
    "de": [
        "Woran würden Sie in den ersten 90 Tagen den Erfolg messen?",
        "Wie ist das Team aufgebaut, und mit wem würde ich am engsten zusammenarbeiten?",
        "Was ist bei {topic} aktuell die größte Herausforderung für das Team?",
        "Wie werden Prioritäten gesetzt, wenn mehrere Bereiche gleichzeitig Aufgaben anfragen?",
    ],
}
GAP_TEXT = {
    "en": "{x} is not on your CV. Be honest: name what comes closest from your own work and say how you would get up to speed.",
    "de": "{x} steht nicht in Ihrem Lebenslauf. Seien Sie ehrlich: Nennen Sie, was aus Ihrer Arbeit am nächsten dran ist, und wie Sie sich einarbeiten würden.",
}
HOOK_TEXT = {
    "en": "Build your answer on: {x} (situation, task, action, result).",
    "de": "Bauen Sie Ihre Antwort darauf auf: {x} (Situation, Aufgabe, Handlung, Ergebnis).",
}


def _history(profile: Profile) -> list[tuple[str, str]]:
    """(ledger id, text) of the candidate's real bullets and projects, most recent first."""
    items: list[tuple[str, str]] = []
    for e in sorted(profile.experience, key=lambda x: x.start.sort_key(), reverse=True):
        items += [(f"{e.id}.b{i + 1}", b.text) for i, b in enumerate(e.bullets)]
    for p in profile.projects:
        items += [(f"{p.id}.b{i + 1}", b.text) for i, b in enumerate(p.bullets)]
        if p.description:
            items.append((p.id, p.description))
    return items


def star_hooks(profile: Profile, lang: Lang) -> list[StarHook]:
    history = _history(profile)
    used: set[str] = set()
    hooks: list[StarHook] = []
    for question, pattern in BEHAVIORAL[lang]:
        regex = re.compile(pattern, re.IGNORECASE)
        pick = next((h for h in history if h[0] not in used and regex.search(h[1])), None)
        pick = pick or next((h for h in history if h[0] not in used), None)
        if pick is None:
            continue
        used.add(pick[0])
        hooks.append(
            StarHook(
                question=question,
                source_id=pick[0],
                hint=HOOK_TEXT[lang].format(x=pick[1].rstrip(".")),
            )
        )
    return hooks


def _example_for(profile: Profile, term: Term) -> str | None:
    for e in sorted(profile.experience, key=lambda x: x.start.sort_key(), reverse=True):
        text = " ".join([e.title, *(b.text for b in e.bullets), *e.technologies])
        if term_matches(term, text):
            return e.company
    return None


def _skill_name(key: str) -> str:
    return key.split(":", 1)[-1].replace("-", " ")


def _topic_line(label: str, where: str | None, lang: Lang) -> str:
    if lang == "de":
        if where:
            return f"{label}: nennen Sie ein echtes Beispiel aus {where}."
        return f"{label}: Grundlagen erklären können und wie Sie es hier einsetzen würden."
    if where:
        return f"{label}: tell one real example from {where}."
    return f"{label}: be ready to explain the basics and how you would use it here."


def build_prep(
    profile: Profile, jd: JobDescription, detail: AtsDetail, known_gaps: set[str], lang: Lang
) -> InterviewPrep:
    ordered = sorted(detail.terms, key=lambda t: -t.weight)
    technical = [
        _topic_line(term.label, _example_for(profile, term), lang)
        for term in ordered
        if term.kind not in ("language", "cert")
    ]
    research = [
        f"What {jd.company} does and for whom. Start with the posting itself and the company website."
    ]
    if jd.responsibilities:
        research.append(f"The work of the role: {jd.responsibilities[0].rstrip('.')}.")
    if jd.location:
        research.append(f"Location and working model: {jd.location}.")
    research.append(
        "Recent news, products and the LinkedIn page of the company"
        + (f" and of {jd.contact_person}." if jd.contact_person else ".")
    )
    topic = (
        technical[0].split(":")[0]
        if technical
        else (jd.responsibilities[0] if jd.responsibilities else jd.role_title)
    )
    ask = [q.format(topic=topic) for q in ASK[lang]]

    gaps = [t.label for t in detail.terms if t.label in detail.report.missing and t.weight == 2]
    gaps += [
        _skill_name(k).title() for k in sorted(known_gaps) if _skill_name(k).title() not in gaps
    ]
    return InterviewPrep(
        technical_topics=technical[:MAX_TECHNICAL],
        behavioral=star_hooks(profile, lang),
        company_research=research,
        questions_to_ask=ask,
        gaps_to_address=[GAP_TEXT[lang].format(x=g) for g in gaps[:MAX_GAPS]],
    )
