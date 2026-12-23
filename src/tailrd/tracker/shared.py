"""Profiles that keep their own applications but share one mailbox.

An employer sees one person there, so only one of these profiles may apply for a job. Another one
may take over once it is withdrawn; the job is then locked in the profile that withdrew."""

from __future__ import annotations

from tailrd.config import Settings
from tailrd.errors import ProfileValidationError
from tailrd.jd.dupes import jd_hash
from tailrd.jd.slug import role_key
from tailrd.mail.match import is_searchable_job_id
from tailrd.models.application import Application, Status
from tailrd.models.jd import JobDescription
from tailrd.profile.registry import ProfileRegistry
from tailrd.profile.store import ProfileStore
from tailrd.tracker.lookup import company_key, is_submitted
from tailrd.tracker.repo import TrackerRepo


def _addresses(settings: Settings, registry: ProfileRegistry, profile_id: str) -> set[str]:
    """Where a profile's employer replies arrive: its Gmail account and its contact email."""
    own_id = "" if profile_id == registry.list()[0].id else profile_id
    profile = ProfileStore(registry.dir_of(profile_id)).load()
    contact = (profile.contact.email or "") if profile is not None else ""
    found = {settings.gmail_account_of(own_id)[0], str(contact)}
    return {a.strip().casefold() for a in found if a.strip()}


def same_mailbox_apps(
    settings: Settings, repo: TrackerRepo
) -> tuple[list[Application], dict[str, str]]:
    """After a complete switch: applications of the other profiles that share a mailbox with this
    one, and all profile names by id (jobs without a known owner are the first profile's)."""
    registry = ProfileRegistry(settings.data_dir)
    profiles = registry.list()
    if not registry.separate or len(profiles) == 1:
        return [], {}
    active = registry.active_id
    mine = _addresses(settings, registry, active)
    names = {p.id: p.name for p in profiles}
    sharing = {
        p.id for p in profiles if p.id != active and mine & _addresses(settings, registry, p.id)
    }
    if not sharing:
        return [], names
    owned = (
        a.model_copy(update={"profile": a.profile if a.profile in names else profiles[0].id})
        for a in repo.list_all(every_profile=True)
    )
    return [a for a in owned if a.profile in sharing], names


def _same_job(a: Application, b: Application) -> bool:
    if role_key(a.role) != role_key(b.role):
        return False
    if a.jd_hash and a.jd_hash == b.jd_hash:
        return True
    if company_key(a.company) != company_key(b.company):
        return False
    # Two openings with the same title have different reference numbers.
    refs = (a.job_id.strip().casefold(), b.job_id.strip().casefold())
    return refs[0] == refs[1] or not all(is_searchable_job_id(r) for r in refs)


def blocked_reason(settings: Settings, job: Application) -> str:
    """Why this profile may not apply for the job, or empty. A job it already applied for and did
    not withdraw stays its own: only its progress is recorded."""
    repo = TrackerRepo(settings.data_dir / "tailrd.db")
    others, names = same_mailbox_apps(settings, repo)
    rivals = [a for a in others if is_submitted(a) and _same_job(a, job)]
    if not rivals:
        return ""
    own = [a for a in repo.list_all() if is_submitted(a) and _same_job(a, job)]
    if any(a.status != "withdrawn" for a in own):
        return ""
    active = next((a for a in rivals if a.status != "withdrawn"), None)
    name = names[(active or rivals[0]).profile]
    if own:
        return (
            f'This job is locked here: you withdrew it in this profile, and your profile "{name}" '
            "applied for it too. Both use the same mailbox."
        )
    if active is None:
        return ""
    return (
        f'Your profile "{name}" already applied for this job with the same mailbox '
        f"(status: {active.status}). Continue there, or withdraw that application first. Once "
        f'this profile has applied, the job is locked in "{name}".'
    )


def job_of(jd: JobDescription) -> Application:
    return Application(
        company=jd.company, role=jd.role_title, job_id=jd.job_id, jd_hash=jd_hash(jd.raw_text)
    )


def check_may_apply(settings: Settings, job: Application, status: Status = "applied") -> None:
    """Raise when another profile on the same mailbox has the job. Withdrawing is always fine."""
    if status not in ("draft", "withdrawn") and (reason := blocked_reason(settings, job)):
        raise ProfileValidationError(reason)
