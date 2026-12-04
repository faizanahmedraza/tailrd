"""Gmail check: read replies, match them to applications, and update the tracker (in-memory only)."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta

from tailrd.config import Settings
from tailrd.errors import MailError
from tailrd.logging_setup import get_logger
from tailrd.mail.classify import classify
from tailrd.mail.gmail import GmailImapSource, MailSource, Relevant
from tailrd.mail.match import best_match, company_tokens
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
from tailrd.tracker.repo import TrackerRepo

log = get_logger("mail.service")

# Applications a reply can still move: drafts may have been sent outside Tailrd.
_RANK: dict[str, int] = {"draft": 0, "applied": 1, "interview": 2, "offer": 3}
_CLOSED = ("rejected", "withdrawn")
_APPLICATION_WORDS = re.compile(
    r"\b(?:application|applying|applied|candidacy|candidate|interview|offer|position|role|"
    r"vacancy|recruit\w*|talent|hiring|bewerbung\w*|bewerber\w*|absage|zusage|einladung|"
    r"gespräch|gespraech|vorstellung\w*|stelle|karriere|career\w*)\b",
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
        raise MailError("Choose at least one folder: Primary, Spam or Trash.")
    return picked


def source_for(settings: Settings) -> MailSource:
    if not settings.gmail_configured:
        raise MailError(
            "Gmail is not set up. Put TAILRD_GMAIL_ADDRESS and TAILRD_GMAIL_APP_PASSWORD (an app "
            "password from your Google Account) in .env, then restart Tailrd."
        )
    return GmailImapSource(
        settings.gmail_address.strip(), settings.gmail_app_password.get_secret_value()
    )


def header_filter(apps: list[Application]) -> Relevant:
    """Should the full email be downloaded? Yes for an application word, job ref, or tracked company."""
    distinctive_firsts: set[str] = set()
    generic_groups: list[list[str]] = []
    refs: list[str] = []
    for a in apps:
        tokens, distinctive = company_tokens(a.company)
        if tokens:
            if distinctive:
                distinctive_firsts.add(tokens[0])
            else:
                generic_groups.append(tokens)
        ref = a.job_id.strip()
        if len(ref) >= 4 and not ref.casefold().startswith("ref-"):
            refs.append(ref.casefold())

    def relevant(message: MailMessage) -> bool:
        head = f"{message.sender_name} {message.sender_address} {message.subject}".casefold()
        if _APPLICATION_WORDS.search(message.subject):
            return True
        if any(r in head for r in refs):
            return True
        if any(
            (len(f) >= 4 and f in head) or re.search(rf"\b{re.escape(f)}", head)
            for f in distinctive_firsts
        ):
            return True
        return any(all(t in head for t in group) for group in generic_groups)

    return relevant


@dataclass
class Applied:
    proposal: Proposal
    done: bool
    reason: str = ""


@dataclass
class ScanResult:
    read: int = 0  # emails looked at
    replies: int = 0  # emails that are a reply about an application
    proposals: list[Proposal] = field(default_factory=list)  # waiting for user review
    applied: list[Applied] = field(default_factory=list)  # updated directly when auto_apply=True
    folders: list[Folder] = field(default_factory=list)


def _utc_key(dt: datetime | None) -> datetime:
    if dt is None:
        return datetime.min.replace(tzinfo=UTC)
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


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
    apps = [a for a in repo.list_all() if a.status not in _CLOSED]
    chosen = folders_from(settings, folders)
    result = ScanResult(folders=chosen)
    if not apps:
        return result
    since = (today or date.today()) - timedelta(days=days or settings.mail_scan_days)
    messages = (source or source_for(settings)).fetch(chosen, since, header_filter(apps))
    seen: set[str] = set()
    found: list[Proposal] = []
    for message in sorted(messages, key=lambda m: _utc_key(m.received)):
        if message.key in seen:
            continue
        seen.add(message.key)
        result.read += 1
        verdict = classify(message)
        if verdict is None:
            continue
        match, also = best_match(apps, message)
        if match is None or match.app.id is None:
            continue
        result.replies += 1
        target = next_status(match.app.status, verdict.kind)
        if target is None:
            continue
        found.append(
            Proposal(
                key=message.key,
                folder=message.folder,
                received=message.received,
                sender=(message.sender_name or message.sender_address)[:200],
                subject=message.subject[:300],
                kind=verdict.kind,
                evidence=verdict.evidence,
                app_id=match.app.id,
                company=match.app.company,
                role=match.app.role,
                also_ids=also,
                current_status=match.app.status,
                proposed_status=target,
            )
        )
    if auto_apply:
        # Auto-apply unambiguous matches; ambiguous multi-role matches stay for user review.
        auto_items = [p for p in found if not p.also_ids]
        pending_items = [p for p in found if p.also_ids]
        if auto_items:
            result.applied = apply_proposals(settings, auto_items, today=today)
    else:
        pending_items = found
    result.proposals = with_apps(
        sorted(pending_items, key=lambda p: _utc_key(p.received), reverse=True), repo
    )
    log.info(
        "mail check: %d emails, %d replies, %d pending, %d auto-applied",
        result.read,
        result.replies,
        len(result.proposals),
        sum(1 for a in result.applied if a.done),
    )
    return result


def with_apps(proposals: Sequence[Proposal], repo: TrackerRepo) -> list[Proposal]:
    """Fill in company, role and today's status of the application each proposal is about."""
    out: list[Proposal] = []
    for p in proposals:
        app = repo.get(p.app_id)
        if app is None:
            continue
        out.append(
            p.model_copy(
                update={"company": app.company, "role": app.role, "current_status": app.status}
            )
        )
    return out


def _note_line(p: Proposal) -> str:
    day = p.received.date().isoformat() if p.received else "?"
    subject = p.subject if len(p.subject) <= 80 else p.subject[:77] + "..."
    return f"[Gmail {day}, {FOLDER_LABELS[p.folder]}] {KIND_LABELS[p.kind]}: {subject}"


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
        day = p.received.date() if p.received else (today or date.today())
        repo.set_status(app.id or p.app_id, target, day, _append_note(app.notes, _note_line(p)))
        updated_prop = p.model_copy(
            update={"company": app.company, "role": app.role, "proposed_status": target}
        )
        results.append(Applied(updated_prop, True))
    return results
