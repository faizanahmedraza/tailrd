"""Gmail check: read replies, match them to applications, and update the tracker (in-memory only)."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta

from tailrd.config import Settings
from tailrd.errors import MailError
from tailrd.logging_setup import get_logger
from tailrd.mail.classify import classify, is_bulk_sender
from tailrd.mail.gmail import GmailImapSource, MailSource, Relevant
from tailrd.mail.match import (
    best_match,
    company_tokens,
    is_ats,
    is_searchable_job_id,
    score,
)
from tailrd.mail.models import (
    FOLDER_LABELS,
    FOLDERS,
    KIND_LABELS,
    KIND_STATUS,
    Folder,
    MailKind,
    MailMessage,
    Proposal,
)
from tailrd.models.application import Application, Status
from tailrd.profile.registry import ProfileRegistry
from tailrd.tracker.repo import TrackerRepo
from tailrd.tracker.shared import blocked_reason, same_mailbox_apps

log = get_logger("mail.service")

# Applications a reply can still move: drafts may have been sent outside Tailrd.
_RANK: dict[str, int] = {"draft": 0, "applied": 1, "interview": 2, "offer": 3}
_CLOSED = ("rejected", "withdrawn")
_APPLICATION_WORDS = re.compile(
    r"\b(?:application|applying|applied|candidacy|candidate|interview|offer|position|role|"
    r"vacancy|recruit\w*|talent|hiring|thank\w* for (?:applying|your (?:application|interest))|"
    r"bewerbung\w*|bewerber\w*|absage|zusage|einladung|eingangsbestätigung|bewerbungsbestätigung|"
    r"rückmeldung|rueckmeldung|gespräch|gespraech|vorstellung\w*|stelle|karriere|career\w*)\b",
    re.IGNORECASE,
)
NOTE_LIMIT = 2000


def next_status(current: Status, kind: MailKind) -> Status | None:
    """The status the reply leads to, or None when it would not move the application forward."""
    target = KIND_STATUS[kind]
    if current in _CLOSED:
        return None
    if target == "rejected":
        return "rejected" if current != "offer" else None
    return target if _RANK[target] > _RANK.get(current, 0) else None


def folders_from(settings: Settings, chosen: Sequence[str] | None = None) -> list[Folder]:
    wanted = [f.strip().lower() for f in (chosen or settings.mail_folders.split(","))]
    picked = [f for f in FOLDERS if f in wanted]
    if not picked:
        raise MailError("Choose at least one folder: Primary, Updates, Spam, Trash or All Mail.")
    return picked


def source_for(settings: Settings) -> MailSource:
    if not settings.gmail_configured:
        if ProfileRegistry(settings.data_dir).own_id:
            raise MailError(
                "This profile has no Gmail account of its own. Switch to it in the web page and "
                "add the account under Settings, Gmail replies."
            )
        raise MailError(
            "Gmail is not set up. Put TAILRD_GMAIL_ADDRESS and TAILRD_GMAIL_APP_PASSWORD (an app "
            "password from your Google Account) in .env, then restart Tailrd."
        )
    return GmailImapSource(*settings.gmail_account)


def header_filter(apps: list[Application]) -> Relevant:
    """Should the full email be downloaded? Yes for an application word, job ref, ATS sender or
    tracked company in the sender or subject. All lookups are compiled once per scan."""
    names: set[str] = set()
    generic_groups: list[list[str]] = []
    refs: set[str] = set()
    for a in apps:
        tokens, distinctive = company_tokens(a.company)
        if distinctive:
            names.add(tokens[0])
        elif tokens:
            generic_groups.append(tokens)
        ref = a.job_id.strip().casefold()
        if is_searchable_job_id(ref):
            refs.add(ref)
    # Long names also match inside a domain or joined word ("brose" in "brosegroup"); short ones
    # only at a word start, so "ai" never matches "mail".
    long_names = sorted(n for n in names if len(n) >= 4)
    short_names = sorted(n for n in names if len(n) < 4)
    parts = [re.escape(n) for n in long_names] + [rf"\b{re.escape(n)}" for n in short_names]
    company_rx = re.compile("|".join(parts)) if parts else None

    def relevant(message: MailMessage) -> bool:
        if is_bulk_sender(message.sender_address):
            return False
        if _APPLICATION_WORDS.search(message.subject) or is_ats(message.sender_domain):
            return True
        head = f"{message.sender_name} {message.sender_address} {message.subject}".casefold()
        if any(r in head for r in refs):
            return True
        if company_rx is not None and company_rx.search(head):
            return True
        return any(all(t in head for t in group) for group in generic_groups)

    return relevant


@dataclass
class Applied:
    proposal: Proposal
    done: bool
    reason: str = ""


@dataclass
class Unmatched:
    """An employer reply that matched no tracked application (maybe applied outside Tailrd)."""

    folder: Folder
    kind: MailKind
    evidence: str
    sender: str
    subject: str
    received: datetime | None
    profile: str = ""  # the profile on the same mailbox whose application this is about

    @property
    def folder_label(self) -> str:
        return FOLDER_LABELS[self.folder]

    @property
    def kind_label(self) -> str:
        return KIND_LABELS[self.kind]

    @property
    def note(self) -> str:
        about = f"is about the profile '{self.profile}'" if self.profile else "matched no tracked"
        return (
            f"[{self.folder_label}] {self.kind_label} ({self.evidence!r}) {about} "
            f"application: from={self.sender!r} subject={self.subject!r}"
        )


@dataclass
class Unclassified:
    """An email about an open application whose meaning the rules could not pin down."""

    folder: Folder
    company: str
    status: Status
    sender: str
    subject: str
    body_chars: int

    @property
    def note(self) -> str:
        return (
            f"[{FOLDER_LABELS[self.folder]}] matched {self.company} ({self.status}) but did not "
            f"classify: from={self.sender!r} subject={self.subject!r} (body={self.body_chars} chars)"
        )


@dataclass
class ScanResult:
    read: int = 0  # emails looked at
    replies: int = 0  # emails that are a reply about an application
    proposals: list[Proposal] = field(default_factory=list)  # waiting for user review
    applied: list[Applied] = field(default_factory=list)  # updated directly when auto_apply=True
    folders: list[Folder] = field(default_factory=list)
    unmatched: list[Unmatched] = field(default_factory=list)  # replies with no tracked application
    unclassified: list[Unclassified] = field(default_factory=list)  # tracked company, unclear kind

    @property
    def skipped_notes(self) -> list[str]:
        """One line per email that was set aside, for `tracker scan-mail --explain`."""
        return [u.note for u in self.unclassified] + [u.note for u in self.unmatched]


def _utc_key(dt: datetime | None) -> datetime:
    if dt is None:
        return datetime.min.replace(tzinfo=UTC)
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def _dedupe_pending(proposals: Sequence[Proposal]) -> list[Proposal]:
    """Keep only the latest (decisive) proposal per application for Pending review."""
    latest: dict[tuple[int, bool], Proposal] = {}
    for p in proposals:  # an unsure one never hides a clear one
        latest[p.app_id, p.check_first] = p
    return list(latest.values())


def scan(
    settings: Settings,
    *,
    source: MailSource | None = None,
    folders: Sequence[str] | None = None,
    days: int | None = None,
    today: date | None = None,
    auto_apply: bool = False,
) -> ScanResult:
    """Read the chosen folders and return (or auto-apply) proposals without storing emails on disk."""
    repo = TrackerRepo(settings.data_dir / "tailrd.db")
    all_apps = repo.list_all()
    open_apps = [a for a in all_apps if a.status not in _CLOSED]
    other_apps, profile_names = same_mailbox_apps(settings, repo)
    chosen = folders_from(settings, folders)
    result = ScanResult(folders=chosen)
    if not open_apps:
        return result
    since = (today or date.today()) - timedelta(days=days or settings.mail_scan_days)
    messages = (source or source_for(settings)).fetch(chosen, since, header_filter(open_apps))
    seen: set[str] = set()
    found: list[Proposal] = []
    # Status each application would have after the emails read so far (oldest first), so a
    # second receipt or a receipt after an interview invitation proposes nothing new.
    status_now: dict[int, Status] = {a.id: a.status for a in all_apps if a.id is not None}
    clear_now = dict(
        status_now
    )  # the same from clear emails only: an unsure one hides none of them
    apps_by_id = {a.id: a for a in all_apps if a.id is not None}
    noted: Counter[tuple[int | None, str]] = Counter()  # recorded emails found again, by note
    for message in sorted(messages, key=lambda m: _utc_key(m.received)):
        if message.key in seen:
            continue
        seen.add(message.key)
        result.read += 1
        verdict = classify(message)
        # Match against all tracked applications (including closed ones) so an email from an
        # already-rejected company is never reassigned to an unrelated open application.
        match, also = best_match(all_apps, message)
        sender = (message.sender_name or message.sender_address)[:200]
        if verdict is None:
            if match is not None and match.app.status not in _CLOSED:
                result.unclassified.append(
                    Unclassified(
                        folder=message.folder,
                        company=match.app.company,
                        status=match.app.status,
                        sender=message.sender_address or sender,
                        subject=message.subject[:300],
                        body_chars=len(message.body),
                    )
                )
            continue
        mark = _note_mark(message.received, verdict.kind, message.subject[:300])
        rival = best_match(other_apps, message)[0] if other_apps else None
        other_name = profile_names.get(rival.app.profile, "") if rival is not None else ""
        # Another profile on this mailbox fits better, or has already recorded this very email.
        theirs = rival is not None and (
            match is None
            or rival.score > match.score
            or (
                rival.score == match.score
                and (
                    mark in _note_marks(rival.app.notes)
                    or bool(blocked_reason(settings, match.app))
                )
            )
        )
        if theirs or match is None or match.app.id is None:
            result.unmatched.append(
                Unmatched(
                    folder=message.folder,
                    kind=verdict.kind,
                    evidence=verdict.evidence,
                    sender=sender,
                    subject=message.subject[:300],
                    received=message.received,
                    profile=other_name if theirs else "",
                )
            )
            continue
        result.replies += 1
        # An email recorded earlier is not used again: not for a second application at the same
        # company, and not for one the user has set back.
        candidates = [match.app, *(apps_by_id[i] for i in also)]
        recorded = next(
            (a.id for a in candidates if _note_marks(a.notes).count(mark) > noted[a.id, mark]), None
        )
        if recorded is not None:
            noted[recorded, mark] += 1
            continue
        now = clear_now if match.job_fits else status_now
        current = now.get(match.app.id, match.app.status)
        target = next_status(current, verdict.kind)
        if target is None and also:
            # Equal candidates at one company: the reply belongs to one it can still move (a
            # receipt to the draft, not to the application already marked applied). Still
            # ambiguous, so it waits for review instead of being applied automatically.
            for other_id in also:
                other = apps_by_id[other_id]
                other_status = now.get(other_id, other.status)
                moved = next_status(other_status, verdict.kind)
                if moved is not None:
                    also = [match.app.id, *(i for i in also if i != other_id)]
                    match = score(other, message)
                    current, target = other_status, moved
                    break
        if target is None or match.app.id is None:
            continue
        status_now[match.app.id] = target
        if match.job_fits:
            clear_now[match.app.id] = target
        found.append(
            Proposal(
                key=message.key,
                folder=message.folder,
                received=message.received,
                sender=sender,
                subject=message.subject[:300],
                kind=verdict.kind,
                evidence=verdict.evidence,
                app_id=match.app.id,
                company=match.app.company,
                role=match.app.role,
                also_ids=also,
                other_profile=other_name
                if rival is not None and rival.score == match.score
                else "",
                job_fits=match.job_fits,
                current_status=current,
                proposed_status=target,
            )
        )
    if auto_apply:
        # Auto-apply unambiguous matches; ambiguous multi-role matches and direct draft->rejected
        # jumps (without an application receipt) stay for user review.
        def _can_auto(p: Proposal) -> bool:
            if p.also_ids or p.check_first:
                return False
            return not (p.current_status == "draft" and p.proposed_status == "rejected")

        auto_items = [p for p in found if _can_auto(p)]
        pending_items = _dedupe_pending([p for p in found if not _can_auto(p)])
        if auto_items:
            result.applied = apply_proposals(settings, auto_items, today=today)
    else:
        pending_items = _dedupe_pending(found)
    result.proposals = with_apps(
        sorted(pending_items, key=lambda p: _utc_key(p.received), reverse=True), repo
    )
    result.unmatched.sort(key=lambda u: _utc_key(u.received), reverse=True)
    log.info(
        "mail check: %d emails, %d replies, %d pending, %d auto-applied, %d unmatched",
        result.read,
        result.replies,
        len(result.proposals),
        sum(1 for a in result.applied if a.done),
        len(result.unmatched),
    )
    return result


def with_apps(proposals: Sequence[Proposal], repo: TrackerRepo) -> list[Proposal]:
    """Fill in company, role and today's status of the application each proposal is about;
    proposals whose application was deleted are dropped. One query, however many proposals."""
    apps = {a.id: a for a in repo.list_all()} if proposals else {}
    out: list[Proposal] = []
    for p in proposals:
        app = apps.get(p.app_id)
        if app is None:
            continue
        out.append(
            p.model_copy(
                update={"company": app.company, "role": app.role, "current_status": app.status}
            )
        )
    return out


def _note_mark(received: datetime | None, kind: MailKind, subject: str) -> str:
    """What identifies an email in a note; without the folder, since emails get moved."""
    day = received.date().isoformat() if received else "?"
    subject = " ".join(subject.split())
    subject = subject if len(subject) <= 80 else subject[:77] + "..."
    return f"{day} {KIND_LABELS[kind]}: {subject}"


def _note_marks(notes: str) -> list[str]:
    found = re.findall(r"\[Gmail (\S+), [^\]]+\] (.+)", notes)
    return [f"{day} {' '.join(rest.split())}" for day, rest in found]


def _note_line(p: Proposal) -> str:
    day, _, rest = _note_mark(p.received, p.kind, p.subject).partition(" ")
    return f"[Gmail {day}, {FOLDER_LABELS[p.folder]}] {rest}"


def _append_note(notes: str, line: str) -> str:
    combined = f"{notes.rstrip()}\n{line}" if notes.strip() else line
    return combined[-NOTE_LIMIT:]


def apply_proposals(
    settings: Settings,
    proposals: Sequence[Proposal],
    today: date | None = None,
    overrides: dict[str, Status] | None = None,
) -> list[Applied]:
    """Apply the chosen proposals, oldest email first, so the last reply decides the status."""
    repo = TrackerRepo(settings.data_dir / "tailrd.db")
    chosen = sorted(proposals, key=lambda p: _utc_key(p.received))
    results: list[Applied] = []
    for p in chosen:
        app = repo.get(p.app_id)
        if app is None:
            results.append(Applied(p, False, "the application was deleted"))
            continue
        override = overrides.get(p.key) if overrides else None
        target = override if override is not None else next_status(app.status, p.kind)
        if target is None:
            results.append(Applied(p, False, f"already {app.status}"))
            continue
        if target not in ("draft", "withdrawn") and blocked_reason(settings, app):
            results.append(Applied(p, False, "another profile on this mailbox has this job"))
            continue
        day = p.received.date() if p.received else (today or date.today())
        repo.set_status(
            app.id or p.app_id,
            target,
            day,
            _append_note(app.notes, _note_line(p)),
            applied_at=p.received,
        )
        updated_prop = p.model_copy(
            update={"company": app.company, "role": app.role, "proposed_status": target}
        )
        results.append(Applied(updated_prop, True))
    return results
