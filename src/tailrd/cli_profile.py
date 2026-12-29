"""`tailrd profile ...` commands."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import typer

from tailrd.cli_common import handle_errors, make_service, optional_llm, print_changes
from tailrd.config import get_settings
from tailrd.errors import ProfileValidationError
from tailrd.llm.base import LlmRequest
from tailrd.llm.payload import build_ledger, check_request, redact_personal
from tailrd.mail.accounts import delete_with_account
from tailrd.models.profile import Profile
from tailrd.pipeline import assets_for
from tailrd.profile.answers import AnswersLog
from tailrd.profile.check import KIND_LABELS, check_profile
from tailrd.profile.documents import (
    add_additional_doc,
    build_portal_fields,
    list_additional_docs,
)
from tailrd.profile.edit import add_item, delete_value, set_value
from tailrd.profile.extract_text import normalize_text
from tailrd.profile.registry import PIN_ENV, ProfileRegistry, clean_name
from tailrd.profile.service import ProfileService

profile_app = typer.Typer(help="View and edit your stored profile.", no_args_is_help=True)


def _require_profile() -> tuple[Profile, ProfileService]:
    service = make_service()
    profile = service.store.load()
    if profile is None:
        raise ProfileValidationError("No profile yet. Run: tailrd profile import <file>")
    return profile, service


def _save_with_confirmation(new: Profile, yes: bool) -> None:
    service = make_service()
    changes = service.propose(new)
    if not changes:
        typer.echo("No changes.")
        return
    print_changes(changes)
    if not yes and not typer.confirm("Apply these changes?"):
        typer.echo("Cancelled. Nothing was changed.")
        raise typer.Exit(1)
    service.commit(new, confirm=True)
    typer.echo(f"Saved ({len(changes)} changes).")


def _ask_separate(name: str) -> bool:
    ProfileRegistry(get_settings().data_dir).check_free()
    typer.echo(
        "Complete switch: this profile has its own applications, unfinished jobs and search\n"
        "preferences; those of the other profiles are hidden, not deleted.\n"
        "Profile only: all profiles share them. Saved answers always follow the profile."
    )
    return typer.confirm(f'Complete switch to "{name}"? (No switches only the profile)')


def _mode_text(separate: bool) -> str:
    return (
        "It has its own applications, unfinished jobs and search preferences."
        if separate
        else "Applications, unfinished jobs and search preferences are shared by all profiles."
    )


@profile_app.command("import")
@handle_errors
def import_cv(
    file: Path | None = typer.Argument(None, help="CV as PDF, DOCX or TXT."),
    paste: bool = typer.Option(False, "--paste", help="Read the CV text from standard input."),
    no_ai: bool = typer.Option(False, "--no-ai", help="Read with simple rules only."),
    yes: bool = typer.Option(False, "--yes", "-y", help="Do not ask for confirmation."),
    ocr: bool = typer.Option(False, "--ocr", help="Read a scanned PDF with local OCR (Tesseract)."),
    new_profile: str | None = typer.Option(
        None, "--new-profile", help="Save into a new profile with this name instead of updating."
    ),
) -> None:
    """Read a CV into your profile. Shows a diff and asks before saving."""
    service = make_service()
    registry = ProfileRegistry(get_settings().data_dir)
    if new_profile is None and not yes and service.store.exists():
        active = registry.active().name
        if not typer.confirm(
            f'You already have the profile "{active}". Update it? (No saves a new profile)',
            default=True,
        ):
            new_profile = typer.prompt("Name of the new profile")
    if new_profile is not None:
        new_profile = clean_name(new_profile)
    llm = None if no_ai else optional_llm()
    if llm is not None and not llm.is_local:
        typer.echo(
            "Note: the CV text (without email, phone and street address) is sent to "
            f"{llm.provider}. Use --no-ai to avoid this."
        )
    if paste:
        pasted = typer.get_text_stream("stdin").read()
        result = service.parse_pasted(pasted, llm, keep_source=False)
        upload = ("pasted-cv.txt", normalize_text(pasted).encode("utf-8"))
    elif file is not None:
        if not file.is_file():
            raise ProfileValidationError(f"File not found: {file}")
        data = file.read_bytes()
        result = service.parse_upload(data, file.name, llm, ocr=ocr, keep_source=False)
        upload = (file.name, data)
    else:
        raise ProfileValidationError("Give a file to import, or use --paste.")

    for warning in result.warnings:
        typer.secho(f"! {warning}", fg=typer.colors.YELLOW)
    if new_profile is not None:
        if not yes and not typer.confirm(f'Create the profile "{new_profile}" from this CV?'):
            typer.echo("Cancelled. Nothing was changed.")
            raise typer.Exit(1)
        separate = registry.separate if yes else _ask_separate(new_profile)
        registry.switch(registry.create(new_profile).id, separate=separate)
        make_service().commit(result.profile, confirm=True)
        typer.echo(f'Saved as the new profile "{new_profile}" and switched to it.')
        typer.echo(_mode_text(separate))
    else:
        _save_with_confirmation(result.profile, yes)
    make_service().store.save_source(upload[1], upload[0])


@profile_app.command("show")
@handle_errors
def show(
    as_json: bool = typer.Option(False, "--json", help="Print the full profile.json."),
) -> None:
    """Show the stored profile."""
    profile, _ = _require_profile()
    if as_json:
        typer.echo(profile.model_dump_json(indent=2))
        return
    c = profile.contact
    typer.echo(f"{c.full_name}  <{c.email or '-'}>  {c.phone or '-'}")
    typer.echo(f"Summary: {profile.summary or '-'}")
    typer.echo("Experience:")
    for e in profile.experience:
        tag = " [only if relevant]" if e.include == "if_relevant" else ""
        typer.echo(
            f"  [{e.id}] {e.title}, {e.company} ({e.start.year}-{e.end.year if e.end else 'present'}){tag}"
        )
    typer.echo("Education:")
    for d in profile.education:
        typer.echo(f"  [{d.id}] {d.degree} {d.field or ''}, {d.institution}")
    typer.echo(f"Skills: {', '.join(s.name for s in profile.skills) or '-'}")
    typer.echo(
        f"Languages: {', '.join(f'{x.language} ({x.level})' for x in profile.languages) or '-'}"
    )
    typer.echo(f"Certifications: {', '.join(x.name for x in profile.certifications) or '-'}")
    typer.echo(f"Projects: {', '.join(p.name for p in profile.projects) or '-'}")
    if profile.references:
        typer.echo("References:")
        for r in profile.references:
            rel = f" ({r.relationship})" if r.relationship else ""
            typer.echo(f"  [{r.id}] {r.name}{rel}  <{r.email or '-'}>  {r.phone or '-'}")


@profile_app.command("summary")
@handle_errors
def summary(
    as_json: bool = typer.Option(
        False, "--json", help="Print the privacy-filtered summary as JSON."
    ),
) -> None:
    """Show privacy-filtered profile facts (no name, contact details, birth data, photo or signature)."""
    profile, service = _require_profile()
    saved = [
        (r.question, r.answer or "")
        for r in AnswersLog(service.store.answers_path).answered_records(only_saved=True)
    ]
    ledger = build_ledger(profile, saved)
    registry = ProfileRegistry(get_settings().data_dir)
    info = registry.active()
    safe_entries = [{"id": e.id, "text": redact_personal(e.text, profile)} for e in ledger.entries]
    assets = assets_for(profile, service.store)
    payload_text = json.dumps(
        {
            "profile_id": info.id,
            "profile": info.name,
            "fixed": bool(registry.pinned),
            "facts": safe_entries,
            "has_photo": assets.photo is not None,
            "has_signature": assets.signature is not None,
            "note": "Name, contact details, photo, signature and personal fields are never shared.",
        },
        ensure_ascii=False,
        indent=2,
    )
    check_request(LlmRequest(system="", user=payload_text), profile)
    if as_json:
        typer.echo(payload_text)
        return
    typer.echo(f"Active profile: {info.name} ({info.id})")
    for item in safe_entries:
        typer.echo(f"  [{item['id']}] {item['text']}")
    typer.echo(
        f"Photo stored: {'yes' if assets.photo else 'no'}  "
        f"Signature stored: {'yes' if assets.signature else 'no'}"
    )


@profile_app.command("check")
@handle_errors
def check() -> None:
    """Find missing numbers, unproven skills, outdated facts and answers that disagree with them."""
    profile, service = _require_profile()
    saved = AnswersLog(service.store.answers_path).answered_records(only_saved=True)
    findings = check_profile(profile, date.today(), saved)
    if not findings:
        typer.echo("Nothing to improve was found.")
        return
    for kind, label in KIND_LABELS.items():
        texts = [f.text for f in findings if f.kind == kind]
        if texts:
            typer.secho(label, bold=True)
        for text in texts:
            typer.echo(f"  - {text}")


@profile_app.command("portal-fields")
@handle_errors
def portal_fields(
    as_json: bool = typer.Option(
        True, "--json/--text", help="Print structured JSON (default) or readable text."
    ),
) -> None:
    """Print full active-profile fields and additional documents for local portal form-filling."""
    profile, service = _require_profile()
    settings = get_settings()
    info = ProfileRegistry(settings.data_dir).active()
    answers = AnswersLog(service.store.answers_path).answered_records(only_saved=True)
    docs = list_additional_docs(service.store.documents_dir, settings.effective_extra_docs_dir)
    data = build_portal_fields(
        profile,
        profile_id=info.id,
        profile_name=info.name,
        answers=answers,
        docs=docs,
    )
    if as_json:
        typer.echo(json.dumps(data, ensure_ascii=False, indent=2))
        return
    c = profile.contact
    typer.echo(f"Active profile: {info.name} ({info.id})")
    typer.echo(f"Name: {c.full_name or '-'} | Email: {c.email or '-'} | Phone: {c.phone or '-'}")
    for ln in c.links:
        typer.echo(f"Link ({ln.label}): {ln.url}")
    if profile.references:
        typer.echo(f"References: {len(profile.references)}")
        for r in profile.references:
            rel = f" ({r.relationship})" if r.relationship else ""
            typer.echo(f"  - {r.name}{rel} | {r.phone or '-'} | {r.email or '-'}")
    typer.echo(f"Additional documents: {len(docs)}")
    for d in docs:
        typer.echo(f"  - {d.name} ({d.source}: {d.path})")


@profile_app.command("docs")
@handle_errors
def profile_docs(
    add_file: Path | None = typer.Option(
        None, "--add", help="Copy a local document into your active profile's documents/ folder."
    ),
    as_json: bool = typer.Option(False, "--json", help="Print document list as JSON."),
) -> None:
    """List or add additional application documents (transcripts, certificates, references...)."""
    settings = get_settings()
    service = make_service()
    if add_file is not None:
        saved = add_additional_doc(service.store.documents_dir, add_file)
        typer.echo(f"Added additional document: {saved.name}")
    docs = list_additional_docs(service.store.documents_dir, settings.effective_extra_docs_dir)
    if as_json:
        typer.echo(
            json.dumps(
                [
                    {
                        "name": d.name,
                        "path": str(d.path),
                        "size_bytes": d.size_bytes,
                        "source": d.source,
                    }
                    for d in docs
                ],
                ensure_ascii=False,
                indent=2,
            )
        )
        return
    if not docs:
        typer.echo(
            "No additional documents yet. Add files with `tailrd profile docs --add <file>` "
            "or set TAILRD_EXTRA_DOCS_DIR in Settings."
        )
        return
    for d in docs:
        typer.echo(f"  [{d.source}] {d.name} ({d.size_bytes} bytes) -> {d.path}")


@profile_app.command("set")
@handle_errors
def set_field(
    path: str = typer.Argument(..., help="For example contact.email or experience[exp-1].title"),
    value: str = typer.Argument(..., help="New value. Use JSON for lists, for example '[\"a\"]'."),
    yes: bool = typer.Option(False, "--yes", "-y"),
) -> None:
    """Change one field."""
    profile, _ = _require_profile()
    _save_with_confirmation(set_value(profile, path, value), yes)


@profile_app.command("add")
@handle_errors
def add(
    list_path: str = typer.Argument(..., help="List to add to, for example skills"),
    item: str = typer.Argument(..., help="JSON object, or plain text for lists of text."),
    yes: bool = typer.Option(False, "--yes", "-y"),
) -> None:
    """Add an item to a list (experience, education, skills, interests, ...)."""
    profile, _ = _require_profile()
    try:
        parsed = json.loads(item)
    except ValueError:
        parsed = item
    _save_with_confirmation(add_item(profile, list_path, parsed), yes)


@profile_app.command("delete")
@handle_errors
def delete(
    path: str = typer.Argument(..., help="Field or list item, for example experience[exp-2]"),
    yes: bool = typer.Option(False, "--yes", "-y"),
) -> None:
    """Delete one field or list item."""
    profile, _ = _require_profile()
    _save_with_confirmation(delete_value(profile, path), yes)


@profile_app.command("forget-answers")
@handle_errors
def forget_answers(
    ids: list[str] = typer.Argument(..., help="Ids shown by `profile summary`, e.g. ans-3 ans-7"),
    yes: bool = typer.Option(False, "--yes", "-y", help="Do not ask for confirmation."),
) -> None:
    """Delete saved answers of the active profile."""
    _, service = _require_profile()
    log = AnswersLog(service.store.answers_path)
    saved = {f"ans-{i}": r for i, r in enumerate(log.answered_records(only_saved=True), 1)}
    unknown = [i for i in ids if i not in saved]
    if unknown:
        raise ProfileValidationError(f"No saved answer {', '.join(unknown)}. Nothing was deleted.")
    for i in dict.fromkeys(ids):
        typer.echo(f"  [{i}] {saved[i].question}")
    if not yes and not typer.confirm("Delete these answers?"):
        typer.echo("Cancelled. Nothing was deleted.")
        raise typer.Exit(1)
    log.forget({saved[i].question_key for i in ids})
    typer.echo(f"Deleted {len(set(ids))} answers. The remaining ones are numbered anew.")


@profile_app.command("wipe")
@handle_errors
def wipe(
    yes: bool = typer.Option(False, "--yes", "-y", help="Skip the typed confirmation."),
) -> None:
    """Delete the profile, answers, uploaded CV, photo and signature."""
    service = make_service()
    if not service.store.dir.exists():
        typer.echo("Nothing to wipe.")
        return
    if not yes:
        typer.secho(
            "This permanently deletes your profile, answers, source CV and assets.",
            fg=typer.colors.RED,
        )
        if typer.prompt("Type DELETE to confirm") != "DELETE":
            typer.echo("Cancelled. Nothing was deleted.")
            raise typer.Exit(1)
    service.store.wipe(confirm=True)
    typer.echo("Profile wiped.")


@profile_app.command("list")
@handle_errors
def list_profiles() -> None:
    """List your profiles. The active one is marked with *."""
    registry = ProfileRegistry(get_settings().data_dir)
    active = registry.active_id
    if registry.pinned:
        typer.echo(f"* {active:<20} {registry.active().name}")
        typer.echo(f"This session is fixed to this profile ({PIN_ENV}).")
        return
    for p in registry.list():
        typer.echo(f"{'*' if p.id == active else ' '} {p.id:<20} {p.name}")
    if len(registry.list()) > 1:
        typer.echo(_mode_text(registry.separate).replace("It has", "Each profile has"))


@profile_app.command("use")
@handle_errors
def use_profile(
    profile_id: str = typer.Argument(..., help="Id shown by `profile list`."),
    separate: bool | None = typer.Option(
        None,
        "--complete/--profile-only",
        help="Complete switch (own applications, unfinished jobs and search preferences) or "
        "only the profile (shared by all). Asked when left out.",
    ),
) -> None:
    """Make another profile the active one: a complete switch, or only the profile."""
    registry = ProfileRegistry(get_settings().data_dir)
    info = registry.get(profile_id)
    if separate is None:
        separate = _ask_separate(info.name)
    registry.switch(info.id, separate=separate)
    typer.echo(f"Now using '{info.name}'. {_mode_text(separate)}")


@profile_app.command("new")
@handle_errors
def new_profile(
    name: str = typer.Argument(..., help="Name of the new profile."),
    copy: bool = typer.Option(False, "--copy", help="Start from a copy of the active profile."),
    separate: bool | None = typer.Option(
        None,
        "--complete/--profile-only",
        help="Complete switch (own applications, unfinished jobs and search preferences) or "
        "only the profile (shared by all). Asked when left out.",
    ),
) -> None:
    """Add a profile and switch to it."""
    registry = ProfileRegistry(get_settings().data_dir)
    if separate is None:
        separate = _ask_separate(clean_name(name))
    info = registry.create(name, copy_from=registry.active_id if copy else None)
    registry.switch(info.id, separate=separate)
    typer.echo(f"Created '{info.name}' ({info.id}) and switched to it. {_mode_text(separate)}")


@profile_app.command("remove")
@handle_errors
def delete_profile(
    profile_id: str = typer.Argument(..., help="Id shown by `profile list`."),
    yes: bool = typer.Option(False, "--yes", "-y", help="Do not ask for confirmation."),
) -> None:
    """Delete a profile and its files."""
    settings = get_settings()
    registry = ProfileRegistry(settings.data_dir)
    info = registry.get(profile_id)
    if not yes and not typer.confirm(f"Delete '{info.name}' and all its files?"):
        raise typer.Exit(0)
    delete_with_account(settings, Path(".env"), profile_id)
    typer.echo(f"Deleted '{info.name}'.")
