"""Quick go or no-go for a job, in plain code, before any AI credits are spent on it.

Every line says what was found. What Tailrd cannot tell is "check", never a silent yes."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
from typing import Literal

from tailrd.errors import JdFetchError, PageStatusError
from tailrd.gaps.detector import experience_years, regular_years
from tailrd.jd.dupes import find_duplicate
from tailrd.jd.fetcher import DownloadedPage, download_page
from tailrd.lang.names import LANG_ALIASES
from tailrd.models.jd import JobDescription
from tailrd.models.profile import Profile
from tailrd.scoring.recommendation import level_rank
from tailrd.search.verify import closed_reason, text_matches_job
from tailrd.tracker.lookup import check_companies, company_key, is_submitted, named_in
from tailrd.tracker.repo import TrackerRepo

State = Literal["ok", "check", "stop"]
MAX_EARLIER = 5  # earlier applications named in one line


@dataclass(frozen=True)
class CheckLine:
    question: str
    state: State
    note: str


@dataclass
class JobCheck:
    lines: list[CheckLine]
    seen: set[int | None] = field(default_factory=set)  # applications already named here

    @property
    def go(self) -> bool:
        return all(line.state != "stop" for line in self.lines)

    @property
    def verdict(self) -> str:
        if not self.go:
            return "No-go"
        open_points = sum(line.state == "check" for line in self.lines)
        if not open_points:
            return "Go"
        return f"Go, but check {open_points} point{'' if open_points == 1 else 's'} yourself"


def _applied_line(
    repo: TrackerRepo, jd: JobDescription, blocked: str
) -> tuple[CheckLine, set[int | None]]:
    question = "Have you already applied there?"
    if blocked:
        return CheckLine(question, "stop", blocked), set()
    stops: dict[int | None, str] = {}
    hints: dict[int | None, str] = {}
    previous = find_duplicate(repo, jd)
    if previous is not None:
        bucket = stops if is_submitted(previous) else hints
        bucket[previous.id] = (
            f"You already worked on this job (#{previous.id}, status: {previous.status})."
        )
    sent = [a for a in repo.list_all() if is_submitted(a)]
    if jd.company.strip():
        found = check_companies(sent, [jd.company])[0]
        same, similar = found.applications, found.similar
    else:  # no company in the text: look for a known one in the heading of the posting
        head = [line for line in jd.raw_text.splitlines() if line.strip()][:3]
        same, similar = [], named_in(sent, " ".join(head))
    for a in same:
        stops.setdefault(
            a.id, f"You already applied to {a.company} (#{a.id} {a.role}, status: {a.status})."
        )
    for a in similar:
        hints[a.id] = f"Similar company name: {a.company} (#{a.id} {a.role}, status: {a.status})."
    notes = [*stops.values(), *hints.values()]
    if len(notes) > MAX_EARLIER:
        notes = [*notes[:MAX_EARLIER], f"... and {len(notes) - MAX_EARLIER} more."]
    if notes:
        state: State = "stop" if stops else "check"
        return CheckLine(question, state, " ".join(notes)), {*stops, *hints}
    if not jd.company.strip():
        return CheckLine(question, "check", "The text does not name the company."), set()
    return CheckLine(question, "ok", f"No application to {jd.company} in your tracker."), set()


def _open_line(
    jd: JobDescription, today: date, downloader: Callable[[str], DownloadedPage]
) -> CheckLine:
    question = "Is the job still open?"
    if reason := closed_reason(DownloadedPage(jd.raw_text, "", "text/plain"), today):
        return CheckLine(question, "stop", f"{reason}.")
    if not jd.source_url:
        return CheckLine(question, "check", "There is no link, so open the posting and look.")
    try:
        page = downloader(jd.source_url)
    except PageStatusError as exc:
        if exc.status in (404, 410):
            return CheckLine(question, "stop", f"The posting is gone (HTTP {exc.status}).")
        return CheckLine(
            question, "check", f"The site blocked the check (HTTP {exc.status}). Open the link."
        )
    except JdFetchError:
        return CheckLine(question, "check", "The page could not be opened. Open the link yourself.")
    if reason := closed_reason(page, today):
        return CheckLine(question, "stop", f"{reason}.")
    if not text_matches_job(page.to_text(), jd.role_title, jd.company):
        return CheckLine(question, "check", "The link opens, but its text does not show this job.")
    return CheckLine(question, "ok", "The page opens and does not say the job is closed.")


_GERMAN = re.compile(r"\b(?:german|deutsch(?:e[rnms]?|kenntnisse\w*|sprach\w*)?)\b", re.IGNORECASE)
_OTHER_LANGUAGE = re.compile(
    r"\b(?:" + "|".join(a for k, v in LANG_ALIASES.items() if k != "german" for a in v) + r")",
    re.IGNORECASE,
)
_OPTIONAL = re.compile(
    r"\b(?:plus|nice[- ]to[- ]have|bonus|advantage\w*|preferred|preferably|ideally|beneficial|"
    r"not (?:required|necessary|needed)|optional|von vorteil|wünschenswert|idealerweise|"
    r"nicht (?:erforderlich|notwendig|nötig))\b",
    re.IGNORECASE,
)
_CEFR = re.compile(r"\b[ABC][12]\b", re.IGNORECASE)
# Wording without a level, read as the level employers usually mean by it.
_WORDS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("native", re.compile(r"\bnative\b|muttersprach|mother tongue", re.IGNORECASE)),
    ("C1", re.compile(r"\bfluent|fließend|verhandlungssicher|business[- ]fluent", re.IGNORECASE)),
)
_SOFT_WORDS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("C1", re.compile(r"\bvery good|excellent|sehr gut|ausgezeichnet|proficien", re.IGNORECASE)),
    ("A2", re.compile(r"\bbasic|grundkenntnis", re.IGNORECASE)),
    ("B2", re.compile(r"\bgood|\bgute?n?\b|solid|working", re.IGNORECASE)),
)
_ABOUT_LANGUAGE = re.compile(
    r"kenntnis|sprach|language|skills|knowledge|spoken|written|command|proficien|wort und schrift",
    re.IGNORECASE,
)


def _level_in(text: str, *, soft: bool) -> str | None:
    if found := _CEFR.findall(text):
        return min(str(level).upper() for level in found)  # "B2/C1" is met by B2
    for level, pattern in (*_WORDS, *(_SOFT_WORDS if soft else ())):
        if pattern.search(text):
            return level
    return None


def german_needed(text: str) -> str | None:
    """The highest German level the posting requires, or None when it names none."""
    needed: list[str] = []
    for part in re.split(r"(?<=[.!?;])\s+|\n", text):
        for m in _GERMAN.finditer(part):
            after = _OTHER_LANGUAGE.split(part[m.end() :], maxsplit=1)[0]
            before = _OTHER_LANGUAGE.split(part[: m.start()])[-1]
            if _OPTIONAL.search(after) or _OPTIONAL.search(before):
                continue
            soft = bool(_ABOUT_LANGUAGE.search(part))
            # The level next to "German" wins: "English C1, German B1" asks for B1.
            near = (_level_in(piece, soft=soft) for piece in (after, before, part))
            if level := next((x for x in near if x), None):
                needed.append(level)
    return max(needed, key=lambda x: level_rank(x) or 0, default=None)


def _german_line(profile: Profile | None, jd: JobDescription) -> CheckLine:
    question = "Does it need more German than you have?"
    if profile is None:
        return CheckLine(question, "check", "There is no profile yet to compare with.")
    mine = next(
        (x.level for x in profile.languages if x.language.lower() in LANG_ALIASES["german"]), ""
    )
    have = level_rank(mine) or 0
    shown = f"your profile shows {mine}" if mine else "your profile shows no German"
    need = german_needed(jd.raw_text)
    if need is not None:
        steps = (level_rank(need) or 0) - have
        said = f"It asks for {need if need == 'native' else 'about ' + need}; {shown}."
        if steps <= 0:
            return CheckLine(question, "ok", said)
        return CheckLine(question, "check" if have and steps == 1 else "stop", said)
    if jd.language == "de" and have < (level_rank("C1") or 0):
        return CheckLine(
            question, "check", f"The posting is in German but names no level; {shown}."
        )
    return CheckLine(question, "ok", "The posting names no German level.")


# shortcut: a short list of big staffing firms in Germany, extend when one slips through
_AGENCIES = frozenset(
    {
        "hays", "randstad", "adecco", "akkodis", "manpower", "experis", "ferchau", "brunel", "gulp",
        "michaelpage", "pagepersonnel", "roberthalf", "robertwalters", "computerfutures", "sthree",
        "amadeusfire", "disag", "dis", "etengo", "solcom", "westhouse", "harveynash", "nigelfrank",
        "darwinrecruitment", "progressiverecruitment", "optaresgmbh", "franklinfitch",
    }
)  # fmt: skip
_AGENCY_NAME = re.compile(
    r"recruit|staffing|personalvermittl|personalberat|personaldienst|zeitarbeit|headhunt|"
    r"executive search|talent solutions",
    re.IGNORECASE,
)
_AGENCY_TEXT = re.compile(
    r"\bon behalf of (?:our|a|my) client|\bour client (?:is|in|based|,)|\bfor (?:my|one of our) clients?\b|"
    r"\bim (?:auftrag|namen) (?:unsere[sr]|eine[sr]) (?:kunde|mandant)\w*|"
    r"\bfür (?:unseren|einen unserer) (?:kunden|mandanten)\b|\barbeitnehmerüberlassung\b|"
    r"\b(?:direkt|personal)vermittlung\b",
    re.IGNORECASE,
)
_NEGATED = re.compile(r"\b(?:no|not|without|keine?|ohne|nicht)\b[^.\n]{0,40}$", re.IGNORECASE)


def _agency_line(jd: JobDescription) -> CheckLine:
    question = "Is it the real employer, not an agency?"
    if jd.company and (company_key(jd.company) in _AGENCIES or _AGENCY_NAME.search(jd.company)):
        return CheckLine(
            question, "stop", f"{jd.company} looks like a recruiting or staffing firm."
        )
    for m in _AGENCY_TEXT.finditer(jd.raw_text):
        if not _NEGATED.search(jd.raw_text[: m.start()]):
            return CheckLine(
                question, "check", f'The text says "{m.group(0)}", so it may be from an agency.'
            )
    if not jd.company:
        return CheckLine(question, "check", "The text does not name the company.")
    return CheckLine(question, "ok", f"No sign of an agency; {jd.company} is named as employer.")


_COUNT_WORDS = {
    "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "ten": 10,
    "zwei": 2, "drei": 3, "vier": 4, "fünf": 5, "sechs": 6, "sieben": 7, "acht": 8, "zehn": 10,
}  # fmt: skip
_YEARS = re.compile(
    rf"(?<![\w.,-])(\d{{1,2}}|{'|'.join(_COUNT_WORDS)})\s*\+?\s*"
    r"(?:(?:-|–|—|to|bis|or more|oder mehr)\s*(?:\d{1,2}\s*)?)?\+?\s*(?:years?|yrs?|jahren?)\b",
    re.IGNORECASE,
)
_ABOUT_EXPERIENCE = re.compile(r"experience|erfahrung|berufspraxis", re.IGNORECASE)
_NOT_A_MINIMUM = re.compile(
    r"\bup to\b|\bbis zu\b|\b(?:we|wir) (?:have|haben|bring|look|blicken|verfügen)\b|\bfounded\b|"
    r"gegründet|\bleading\b|führend",
    re.IGNORECASE,
)
MAX_YEARS_ASKED = 15  # more than this is the company talking about itself


def years_needed(jd: JobDescription) -> int | None:
    """The most years of experience the posting requires ("3-5 years" asks for 3), or None."""
    optional = [r.text for r in jd.nice_to_have]
    needed: list[int] = []
    for part in re.split(r"(?<=[.!?;])\s+|\n", jd.raw_text):
        if (
            not _ABOUT_EXPERIENCE.search(part)
            or _NOT_A_MINIMUM.search(part)
            or _OPTIONAL.search(part)
            or any(text in part for text in optional)
        ):
            continue
        for found in _YEARS.findall(part):
            years = _COUNT_WORDS.get(found.lower()) or int(found)
            if years <= MAX_YEARS_ASKED:
                needed.append(years)
    return max(needed, default=None)


def _years_line(profile: Profile | None, jd: JobDescription, today: date) -> CheckLine:
    question = "Does it ask for more experience than you have?"
    need = years_needed(jd)
    if need is None:
        return CheckLine(question, "ok", "The posting names no number of years.")
    if profile is None:
        return CheckLine(question, "check", f"It asks for {need} years. There is no profile yet.")
    have = experience_years(profile.experience, today)
    said = f"It asks for {need} years; your jobs add up to about {have:g}."
    regular = regular_years(profile.experience, today)
    if regular < need <= have:
        said += f" Without student jobs and thesis work it is about {regular:g}."
    return CheckLine(
        question, "ok" if need <= regular else "check" if need <= have + 1 else "stop", said
    )


_PHD_TITLE = re.compile(r"\bph\.?\s?d\b|\bdoctoral\b|doktorand|promotionsstelle", re.IGNORECASE)
_PHD_TEXT = re.compile(
    r"\b(?:ph\.?\s?d\.?|doctoral)[ -](?:position|project|studentship|program(?:me)?)\b|"
    r"doktorand(?:en|innen)?stelle|promotionsstelle|(?:ziel|möglichkeit|gelegenheit) (?:der|zur) promotion",
    re.IGNORECASE,
)


def _phd_line(jd: JobDescription) -> CheckLine:
    question = "Is it a normal job, not a PhD position?"
    found = _PHD_TITLE.search(jd.role_title) or _PHD_TEXT.search(jd.raw_text)
    if found:
        return CheckLine(
            question, "check", f'It says "{found.group(0)}", so it may be a PhD position.'
        )
    return CheckLine(question, "ok", "No sign of a PhD position.")


_EURO = r"(?:€|eur(?:os?)?\b)"
_PAY = re.compile(
    rf"(?:{_EURO}\s*)?(?<![\d.,])(\d{{2,3}})([.,' ]?\d{{3}}|\s?k)?(?![\d]|[.,]\d{{3}})(?:[.,]00)?\s*{_EURO}?"
    rf"(?:\s*(?:-|–|—|to|bis|and|und)\s*(?:{_EURO}\s*)?(\d{{2,3}})([.,' ]?\d{{3}}|\s?k)"
    rf"(?![\d]|[.,]\d{{3}})(?:[.,]00)?\s*{_EURO}?)?",
    re.IGNORECASE,
)
_ABOUT_PAY = re.compile(
    r"salary|gehalt|compensation|vergütung|verdienst|\bpay\b|\bgross\b|brutto|per year|pro jahr|"
    r"annual|jährlich|\bp\.\s?a\b",
    re.IGNORECASE,
)
_OTHER_MONEY = re.compile(r"funding|budget|revenue|umsatz|raised|referral|finanzierung", re.IGNORECASE)  # fmt: skip


def _yearly_pay(text: str) -> tuple[int, int] | None:
    """Lowest and highest yearly amount in euros in a line of text."""
    for m in _PAY.finditer(text):
        low, low_rest, high, high_rest = m.groups()
        if not re.search(_EURO, m.group(0), re.IGNORECASE) or not (low_rest or high_rest):
            continue
        amounts = (int(low) * 1000, int(high or low) * 1000)
        exact = [
            a + (int(digits) if (digits := re.sub(r"\D", "", rest or "")) else 0)
            for a, rest in zip(amounts, (low_rest, high_rest if high else low_rest), strict=True)
        ]
        if 20_000 <= exact[0] <= exact[1] <= 400_000:
            return exact[0], exact[1]
    return None


def salary_range(text: str) -> tuple[int, int] | None:
    """The yearly salary range in euros a posting names, or None."""
    before = ""
    for line in (x for x in text.splitlines() if x.strip()):
        about_pay = _ABOUT_PAY.search(f"{before} {line}") and not _OTHER_MONEY.search(line)
        if about_pay and (found := _yearly_pay(line)):
            return found
        before = line
    return None


def _pay_line(profile: Profile | None, jd: JobDescription) -> CheckLine:
    question = "Does the pay fit?"
    found = salary_range(jd.raw_text)
    if found is None:
        return CheckLine(question, "ok", "The posting names no yearly salary in euros.")
    low, high = found
    said = (
        f"It pays {low:,} EUR a year" if low == high else f"It pays {low:,} to {high:,} EUR a year"
    )
    wanted = _yearly_pay(profile.extras.salary_expectation or "") if profile else None
    # The amount itself stays out: these lines also go to a connected agent.
    if wanted and high < wanted[0]:
        return CheckLine(question, "check", f"{said}, less than the salary in your profile.")
    return CheckLine(question, "ok", f"{said}.")


_CLEARANCE = re.compile(
    r"security clearance|sicherheitsüberprüfung\b|sicherheitsfreigabe|verschlusssachen",
    re.IGNORECASE,
)
_CITIZEN = re.compile(
    r"\b(?P<place>EU|EEA|European|German|Swiss|US|U\.S\.|UK|British)[- ](?:\w+ )?citizen(?:s|ship)?\b|"
    r"\bcitizenship (?:is )?required|\b(?P<ort>deutsche[rn]?|EU-?|europäische[rn]?) ?"
    r"(?:staatsangehörig\w*|staatsbürger\w*)",
    re.IGNORECASE,
)
_OR_A_PERMIT = re.compile(
    r"permit|\bvisa\b|blue card|authori[sz]ation|right to work|aufenthalt|arbeitserlaubnis|visum|"
    r"regardless|irrespective|unabhängig|ungeachtet",
    re.IGNORECASE,
)
_NO_SPONSOR = re.compile(
    r"\b(?:no|not|cannot|can't|don't|unable|without)\b[^.\n]{0,40}\b(?:visa |work permit )?sponsor\w*|"
    r"\bsponsor\w*[^.\n]{0,20}\bnot (?:available|provided|offered|possible)|"
    r"\bkeine?\b[^.\n]{0,30}\b(?:visa-?\s?sponsoring|visasponsoring|sponsoring)",
    re.IGNORECASE,
)


def _permit_line(profile: Profile | None, jd: JobDescription) -> CheckLine:
    """Quotes the posting only. What the profile says about sponsorship stays on the computer."""
    question = "Does it only take some citizens or permits?"
    x = profile.extras if profile else None
    mine = f"{x.eu_work_permit or ''} {x.work_authorization or ''}" if x else ""
    citizen = bool(re.search(r"\bcitizen|staatsbürger|staatsangehörig", mine, re.IGNORECASE)) and (
        not re.search(r"\b(?:not|non|nicht|keine?)\b", mine, re.IGNORECASE)
    )
    found: list[CheckLine] = []
    for part in re.split(r"(?<=[.!?;])\s+|\n", jd.raw_text):
        if _OPTIONAL.search(part):
            continue
        if m := _CLEARANCE.search(part):
            note = f'It says "{m.group(0)}", which many employers give to citizens only. Ask first.'
            found.append(CheckLine(question, "check", note))
        if (m := _CITIZEN.search(part)) and not _OR_A_PERMIT.search(part):
            place = (m["place"] or m["ort"] or "").casefold()
            if not (citizen and place.startswith(("eu", "eea"))):
                state: State = "check" if citizen or profile is None or not mine.strip() else "stop"
                found.append(CheckLine(question, state, f'It asks for "{m.group(0).strip()}".'))
        if (m := _NO_SPONSOR.search(part)) and not citizen:
            note = f'It says "{m.group(0)}". Compare that with your permit.'
            found.append(CheckLine(question, "check", note))
    found.sort(key=lambda line: line.state != "stop")
    return found[0] if found else CheckLine(question, "ok", "The posting names no such rule.")


def check_job(
    jd: JobDescription,
    profile: Profile | None,
    repo: TrackerRepo,
    today: date,
    *,
    proxy: str = "",
    downloader: Callable[[str], DownloadedPage] | None = None,
    blocked: str = "",
) -> JobCheck:
    """The questions to settle before documents are written. Uses no AI; when the job has a
    link, its page is opened once. blocked: why this profile may not apply (tracker/shared.py)."""
    fetch = downloader or (lambda url: download_page(url, proxy=proxy))
    applied, seen = _applied_line(repo, jd, blocked)
    return JobCheck(
        [
            applied,
            _open_line(jd, today, fetch),
            _german_line(profile, jd),
            _agency_line(jd),
            _years_line(profile, jd, today),
            _phd_line(jd),
            _pay_line(profile, jd),
            _permit_line(profile, jd),
        ],
        seen,
    )
