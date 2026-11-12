"""Profile pages: view, import with editable review, edit, add, delete, wipe."""

from __future__ import annotations

import json
import re
import secrets
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from fastapi import APIRouter, File, Form, Request, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from pydantic import ValidationError

from tailrd.api.profile_forms import (
    CardField,
    card_kind,
    display_values,
    fields_for,
    form_values,
    parse_form,
)
from tailrd.api.profile_view import (
    ADD_TITLES,
    build_sections,
    date_to_json,
    is_date_path,
)
from tailrd.config import Settings
from tailrd.errors import ProfileValidationError, TailrdError
from tailrd.llm.base import LlmClient
from tailrd.llm.factory import try_create_client
from tailrd.llm.ollama import is_ollama_reachable
from tailrd.models.profile import (
    Bullet,
    Education,
    Experience,
    LanguageSkill,
    PartialDate,
    Profile,
    Skill,
)
from tailrd.profile.assets import PHOTO_NAME, SIGNATURE_NAME
from tailrd.profile.diff import Change
from tailrd.profile.edit import (
    VALUE_KEY,
    add_item,
    delete_value,
    get_value,
    set_value,
    update_item,
)
from tailrd.profile.extract_text import normalize_text
from tailrd.profile.ocr import ocr_available
from tailrd.profile.registry import ProfileRegistry
from tailrd.profile.service import ProfileService
from tailrd.profile.store import ProfileStore, migrate

router = APIRouter()


@dataclass
class PendingImport:
    profile: Profile
    warnings: list[str]
    source: str
    upload: tuple[str, bytes] | None = (
        None  # file name and bytes, kept once the import is confirmed
    )


def profile_service(request: Request) -> ProfileService:
    settings: Settings = request.app.state.settings
    return ProfileService(ProfileStore(settings.profile_dir), settings)


def _llm(request: Request) -> LlmClient | None:
    override: LlmClient | None = getattr(request.app.state, "llm", None)
    if override is not None:
        return override
    settings = request.app.state.settings
    if settings.llm_provider == "ollama" and not is_ollama_reachable(settings.llm_base_url):
        return None
    client, _reason = try_create_client(settings)
    return client


def render_page(request: Request, name: str, ctx: dict[str, Any], status: int = 200) -> Response:
    response: Response = request.app.state.templates.TemplateResponse(
        request, name, ctx, status_code=status
    )
    return response


def error_page(request: Request, exc: TailrdError, back: str = "/profile") -> Response:
    return render_page(request, "error.html", {"message": exc.user_message, "back": back}, 400)


def set_flash(request: Request, text: str) -> None:
    request.app.state.flash = text


def redirect(url: str) -> RedirectResponse:
    return RedirectResponse(url, status_code=303)


def _apply_review_edits(profile: Profile, form: Mapping[str, Any]) -> Profile:
    """Apply inline edits and additions submitted on the Review before saving screen."""
    updated = profile.model_copy(deep=True)
    if "contact_full_name" in form:
        updated.contact.full_name = str(form.get("contact_full_name") or "").strip()
        updated.contact.email = str(form.get("contact_email") or "").strip() or None
        updated.contact.phone = str(form.get("contact_phone") or "").strip() or None
        updated.contact.address.street = str(form.get("contact_street") or "").strip() or None
        updated.contact.address.postal_code = (
            str(form.get("contact_postal_code") or "").strip() or None
        )
        updated.contact.address.city = str(form.get("contact_city") or "").strip() or None
        updated.contact.address.country = str(form.get("contact_country") or "").strip() or None
    if "personal_nationality" in form:
        updated.personal.nationality = str(form.get("personal_nationality") or "").strip() or None
    if "summary" in form:
        updated.summary = str(form.get("summary") or "").strip() or None
    if "interests_csv" in form:
        updated.interests = [
            x.strip() for x in str(form.get("interests_csv") or "").split(",") if x.strip()
        ]

    kept_exp: list[Experience] = []
    for i, exp in enumerate(updated.experience):
        if form.get(f"exp_{i}_delete"):
            continue
        if f"exp_{i}_title" in form:
            exp.title = str(form.get(f"exp_{i}_title") or exp.title).strip() or exp.title
        if f"exp_{i}_company" in form:
            exp.company = str(form.get(f"exp_{i}_company") or exp.company).strip() or exp.company
        if f"exp_{i}_location" in form:
            exp.location = str(form.get(f"exp_{i}_location") or "").strip() or None
        if f"exp_{i}_technologies" in form:
            exp.technologies = [
                t.strip()
                for t in str(form.get(f"exp_{i}_technologies") or "").split(",")
                if t.strip()
            ]
        if f"exp_{i}_bullets" in form:
            raw_bullets = str(form.get(f"exp_{i}_bullets") or "")
            exp.bullets = [
                Bullet(text=line.strip()) for line in raw_bullets.splitlines() if line.strip()
            ]
        kept_exp.append(exp)
    updated.experience = kept_exp

    new_exp_company = str(form.get("new_exp_company") or "").strip()
    new_exp_title = str(form.get("new_exp_title") or "").strip()
    if new_exp_company and new_exp_title:
        try:
            start_yr = int(str(form.get("new_exp_start_year") or "2024").strip() or "2024")
        except ValueError:
            start_yr = 2024
        raw_b = str(form.get("new_exp_bullets") or "")
        updated.experience.append(
            Experience(
                id=f"exp-{len(updated.experience) + 1}",
                company=new_exp_company,
                title=new_exp_title,
                location=str(form.get("new_exp_location") or "").strip() or None,
                start=PartialDate(year=max(1950, min(2100, start_yr))),
                bullets=[Bullet(text=ln.strip()) for ln in raw_b.splitlines() if ln.strip()],
            )
        )

    kept_edu: list[Education] = []
    for i, edu in enumerate(updated.education):
        if form.get(f"edu_{i}_delete"):
            continue
        if f"edu_{i}_degree" in form:
            edu.degree = str(form.get(f"edu_{i}_degree") or edu.degree).strip() or edu.degree
        if f"edu_{i}_institution" in form:
            edu.institution = (
                str(form.get(f"edu_{i}_institution") or edu.institution).strip() or edu.institution
            )
        if f"edu_{i}_field" in form:
            edu.field = str(form.get(f"edu_{i}_field") or "").strip() or None
        if f"edu_{i}_grade" in form:
            edu.grade = str(form.get(f"edu_{i}_grade") or "").strip() or None
        kept_edu.append(edu)
    updated.education = kept_edu

    new_edu_inst = str(form.get("new_edu_institution") or "").strip()
    new_edu_deg = str(form.get("new_edu_degree") or "").strip()
    if new_edu_inst and new_edu_deg:
        updated.education.append(
            Education(
                id=f"edu-{len(updated.education) + 1}",
                institution=new_edu_inst,
                degree=new_edu_deg,
                field=str(form.get("new_edu_field") or "").strip() or None,
            )
        )

    if "skills_csv" in form:
        names = [s.strip() for s in str(form.get("skills_csv") or "").split(",") if s.strip()]
        existing_by_name = {s.name.lower(): s for s in updated.skills}
        updated.skills = [existing_by_name.get(n.lower(), Skill(name=n)) for n in names]

    if "languages_csv" in form:
        langs: list[LanguageSkill] = []
        for entry in str(form.get("languages_csv") or "").split(","):
            entry = entry.strip()
            if not entry:
                continue
            if ":" in entry:
                lang_name, lvl = entry.split(":", 1)
                langs.append(LanguageSkill(language=lang_name.strip(), level=lvl.strip() or "B2"))
            else:
                langs.append(LanguageSkill(language=entry, level="fluent"))
        updated.languages = langs

    return updated


@router.get("/profile", response_class=HTMLResponse)
async def profile_page(request: Request) -> Response:
    service = profile_service(request)
    try:
        profile = service.store.load()
    except TailrdError as exc:
        return error_page(request, exc, "/")
    flash = getattr(request.app.state, "flash", None)
    request.app.state.flash = None
    settings = request.app.state.settings
    ctx = {
        "profile": profile,
        "sections": build_sections(profile) if profile else [],
        "flash": flash,
        "provider": settings.llm_provider,
        "is_local": settings.is_local_provider,
        "can_wipe": service.store.dir.exists(),
        "has_ocr": ocr_available(),
        "profile_path": str(service.store.profile_path),
        "has_photo": (service.store.assets_dir / PHOTO_NAME).is_file(),
        "has_signature": (service.store.assets_dir / SIGNATURE_NAME).is_file(),
    }
    return render_page(request, "profile.html", ctx)


@router.get("/profile/export.json")
async def export_profile_json(request: Request, download: int = 0) -> Response:
    profile = profile_service(request).store.load()
    if profile is None:
        return redirect("/profile")
    disposition = "attachment" if download else "inline"
    return Response(
        profile.model_dump_json(indent=2),
        media_type="application/json; charset=utf-8",
        headers={"Content-Disposition": f'{disposition}; filename="profile.json"'},
    )


@router.post("/profile/import-json")
def import_profile_json(request: Request, file: UploadFile | None = File(None)) -> Response:
    limit = request.app.state.settings.max_cv_upload_bytes
    try:
        if file is None or not file.filename:
            raise ProfileValidationError("Choose a profile JSON file.")
        data = file.file.read(limit + 1)
        if len(data) > limit:
            raise ProfileValidationError("This file is too large to be a profile.")
        try:
            raw = json.loads(data.decode("utf-8-sig"))
            if not isinstance(raw, dict):
                raise ValueError("not an object")
            profile = Profile.model_validate(migrate(raw))
        except (ValueError, ValidationError) as exc:
            raise ProfileValidationError(
                "This file is not a Tailrd profile. Use a file saved with Export JSON.",
                detail=str(exc)[:500],
            ) from exc
    except TailrdError as exc:
        return error_page(request, exc)
    pid = secrets.token_urlsafe(8)
    pending: dict[str, PendingImport] = request.app.state.pending
    pending[pid] = PendingImport(profile, [], "json")
    return redirect(f"/profile/review/{pid}")


@router.post("/profile/import")
def import_profile(
    request: Request,
    file: UploadFile | None = File(None),
    text: str = Form(""),
    about_me: str = Form(""),
    use_ai: str = Form(""),
    ocr: str = Form(""),
) -> Response:
    service = profile_service(request)
    llm = _llm(request) if use_ai else None
    pasted = "\n\n".join(part for part in (text.strip(), about_me.strip()) if part)
    source: tuple[str, bytes] | None = None
    try:
        if file is not None and file.filename:
            data = file.file.read(service.settings.max_cv_upload_bytes + 1)
            result = service.parse_upload(
                data, file.filename, llm, ocr=bool(ocr), extra_text=pasted, keep_source=False
            )
            source = (file.filename, data)
        elif pasted:
            result = service.parse_pasted(pasted, llm, keep_source=False)
            source = ("pasted-cv.txt", normalize_text(pasted).encode("utf-8"))
        else:
            raise ProfileValidationError(
                "Choose a CV file, add details, or tell us about yourself."
            )
    except TailrdError as exc:
        return error_page(request, exc)
    pid = secrets.token_urlsafe(8)
    pending: dict[str, PendingImport] = request.app.state.pending
    pending[pid] = PendingImport(result.profile, result.warnings, result.source, source)
    return redirect(f"/profile/review/{pid}")


@router.get("/profile/review/{pid}", response_class=HTMLResponse)
async def review_page(request: Request, pid: str) -> Response:
    pending: PendingImport | None = request.app.state.pending.get(pid)
    if pending is None:
        return redirect("/profile")
    existing = profile_service(request).store.exists()
    changes: list[Change] = [
        c for c in profile_service(request).propose(pending.profile) if not c.path.endswith(".id")
    ]
    return render_page(
        request,
        "review.html",
        {
            "pid": pid,
            "pending": pending,
            "changes": changes,
            "existing": existing,
            "active_name": ProfileRegistry(request.app.state.settings.data_dir).active().name,
            "sections": [] if existing else build_sections(pending.profile),
        },
    )


@router.post("/profile/review/{pid}")
async def review_decision(request: Request, pid: str) -> Response:
    pending: PendingImport | None = request.app.state.pending.pop(pid, None)
    if pending is None:
        return redirect("/profile")
    form = await request.form()
    chosen_action = str(form.get("action") or "confirm")
    if chosen_action == "cancel":
        set_flash(request, "Import cancelled. Nothing was changed.")
        return redirect("/profile")
    try:
        edited_profile = _apply_review_edits(pending.profile, form)
        target_name = ""
        if profile_service(request).store.exists() and form.get("target") == "new":
            registry = ProfileRegistry(request.app.state.settings.data_dir)
            info = registry.create(str(form.get("new_name") or ""))
            registry.switch(info.id)
            target_name = info.name
        service = profile_service(request)
        changes = service.commit(edited_profile, confirm=True)
        if pending.upload is not None:
            service.store.save_source(pending.upload[1], pending.upload[0])
    except TailrdError as exc:
        # The import stays available so the user can pick another name.
        request.app.state.pending[pid] = pending
        return error_page(request, exc, f"/profile/review/{pid}")
    if target_name:
        set_flash(request, f'Saved as the new profile "{target_name}" and switched to it.')
        return redirect("/profile")
    set_flash(
        request,
        f"Profile saved ({len(changes)} changes). View or edit all your saved information below.",
    )
    return redirect("/profile")


def _card_form(request: Request, path: str) -> tuple[Profile, Any, str, list[CardField]]:
    """Profile, the item being edited, its card kind and its field specs."""
    profile = profile_service(request).store.load()
    if profile is None:
        raise ProfileValidationError("There is no profile to edit yet.")
    kind = card_kind(path)
    item = _item_of(profile, path, kind)
    layouts = [(m.id, m.name) for m in request.app.state.registry.list("cv")]
    current = item if isinstance(item, dict) else None
    return profile, item, kind, fields_for(kind, layouts=layouts, current=current)


def _item_of(profile: Profile, path: str, kind: str) -> Any:
    if kind == "summary":
        return profile.summary
    if kind == "contact":
        return profile.contact.model_dump(mode="json")
    if kind in ("extras", "personal", "preferences"):
        return getattr(profile, kind).model_dump(mode="json")
    return get_value(profile, path)


def _card_title(kind: str, item: Any) -> str:
    if isinstance(item, dict):
        for key in ("title", "name", "language", "label", "institution"):
            if item.get(key):
                return str(item[key])
    return {"contact": "contact details", "summary": "summary", "extras": "application details",
            "personal": "personal details", "preferences": "preferences"}.get(kind, "item")  # fmt: skip


@router.get("/profile/edit-card", response_class=HTMLResponse)
async def edit_card_page(request: Request, path: str) -> Response:
    try:
        _profile, item, kind, fields = _card_form(request, path)
    except TailrdError as exc:
        return error_page(request, exc)
    ctx = {"path": path, "title": _card_title(kind, item), "fields": fields,
           "values": display_values(fields, item), "error": None}  # fmt: skip
    return render_page(request, "edit_card.html", ctx)


@router.post("/profile/edit-card")
async def edit_card_submit(request: Request) -> Response:
    form = {k: str(v) for k, v in (await request.form()).items()}
    path = form.get("path", "")
    try:
        profile, item, kind, fields = _card_form(request, path)
    except TailrdError as exc:
        return error_page(request, exc)
    try:
        updated = update_item(profile, path, parse_form(fields, form))
        changes = profile_service(request).commit(updated, confirm=True)
    except TailrdError as exc:
        ctx = {"path": path, "title": _card_title(kind, item), "fields": fields,
               "values": form_values(fields, form), "error": exc.user_message}  # fmt: skip
        return render_page(request, "edit_card.html", ctx, 422)
    set_flash(
        request,
        f"Saved {_card_title(kind, _item_of(updated, path, kind))}." if changes else "No change.",
    )
    return redirect("/profile")


@router.get("/profile/edit", response_class=HTMLResponse)
async def edit_page(request: Request, path: str) -> Response:
    profile = profile_service(request).store.load()
    if profile is None:
        return redirect("/profile")
    try:
        current = get_value(profile, path)
    except TailrdError as exc:
        return error_page(request, exc)
    ctx: dict[str, Any] = {"path": path, "is_date": is_date_path(path), "error": None}
    if ctx["is_date"]:
        d = current if isinstance(current, dict) else {}
        ctx.update(year=d.get("year", ""), month=d.get("month") or "")
    else:
        ctx["value"] = (
            ""
            if current is None
            else (", ".join(map(str, current)) if isinstance(current, list) else str(current))
        )
        ctx["multiline"] = path.endswith((".text", "summary", "description"))
    return render_page(request, "edit_field.html", ctx)


@router.post("/profile/edit")
async def edit_submit(
    request: Request,
    path: str = Form(...),
    value: str = Form(""),
    year: str = Form(""),
    month: str = Form(""),
) -> Response:
    service = profile_service(request)
    profile = service.store.load()
    if profile is None:
        return redirect("/profile")
    is_date = is_date_path(path)
    try:
        new_value = date_to_json(year, month) if is_date else _list_aware(profile, path, value)
        updated = set_value(profile, path, new_value)
        changes = service.commit(updated, confirm=True)
    except TailrdError as exc:
        ctx = {"path": path, "is_date": is_date, "value": value, "year": year, "month": month,
               "multiline": False, "error": exc.user_message}  # fmt: skip
        return render_page(request, "edit_field.html", ctx, 422)
    set_flash(request, f"Saved {path}." if changes else "No change.")
    return redirect("/profile")


def _list_aware(profile: Profile, path: str, value: str) -> str:
    """Text lists are typed as comma separated text in the form."""
    if isinstance(get_value(profile, path), list):
        return json.dumps([v.strip() for v in value.split(",") if v.strip()])
    return value


@router.post("/profile/delete")
async def delete_item(request: Request, path: str = Form(...)) -> Response:
    service = profile_service(request)
    profile = service.store.load()
    if profile is None:
        return redirect("/profile")
    try:
        service.commit(delete_value(profile, path), confirm=True)
    except TailrdError as exc:
        return error_page(request, exc)
    set_flash(request, f"Deleted {path}.")
    return redirect("/profile")


_ENTRY_KEY = re.compile(r"^e(\d+)__(.+)$")


def _split_entries(form: Mapping[str, str]) -> list[dict[str, str]]:
    """The first entry has plain field names; extra ones are prefixed e<N>__."""
    found: dict[int, dict[str, str]] = {0: {}}
    for key, value in form.items():
        m = _ENTRY_KEY.match(key)
        if m:
            found.setdefault(int(m[1]), {})[m[2]] = value
        elif key != "another":
            found[0][key] = value
    return [found[i] for i in sorted(found)]


def _is_blank(fields: list[CardField], values: Mapping[str, str]) -> bool:
    chosen = {f.name for f in fields if f.kind == "select"}
    return not any(v.strip() for k, v in values.items() if k not in chosen)


def _add_ctx(
    request: Request, list_path: str, fields: list[CardField],
    entries: list[dict[str, str]], error: str | None,
) -> dict[str, Any]:  # fmt: skip
    flash = getattr(request.app.state, "flash", None)
    request.app.state.flash = None
    shown = [
        {"prefix": "" if i == 0 else f"e{i}__", "vals": form_values(fields, e)}
        for i, e in enumerate(entries)
    ]
    return {"title": ADD_TITLES[list_path], "list_path": list_path, "fields": fields,
            "entries": shown, "next_index": len(shown), "error": error, "flash": flash}  # fmt: skip


def _add_fields(list_path: str) -> list[CardField]:
    return fields_for("links" if list_path == "contact.links" else list_path)


@router.get("/profile/add/{list_path:path}", response_class=HTMLResponse)
async def add_page(request: Request, list_path: str) -> Response:
    if list_path not in ADD_TITLES:
        return error_page(request, ProfileValidationError("You cannot add items here."))
    ctx = _add_ctx(request, list_path, _add_fields(list_path), [{}], None)
    return render_page(request, "add_item.html", ctx)


@router.post("/profile/add/{list_path:path}")
async def add_submit(request: Request, list_path: str) -> Response:
    service = profile_service(request)
    if list_path not in ADD_TITLES:
        return error_page(request, ProfileValidationError("You cannot add items here."))
    form = {k: str(v) for k, v in (await request.form()).items()}
    fields = _add_fields(list_path)
    entries = _split_entries(form)
    # Untouched extra entries are skipped; a lone blank entry still reports what is missing.
    filled = [e for e in entries if not _is_blank(fields, e)] or entries[:1]
    profile = service.store.load() or Profile()
    try:
        for n, entry in enumerate(filled, 1):
            try:
                values = parse_form(fields, entry)
            except ProfileValidationError as exc:
                if len(filled) == 1:
                    raise
                raise ProfileValidationError(f"Entry {n}: {exc.user_message}") from exc
            profile = add_item(profile, list_path, values.get(VALUE_KEY, values))
        service.commit(profile, confirm=True)
    except TailrdError as exc:
        ctx = _add_ctx(request, list_path, fields, entries, exc.user_message)
        return render_page(request, "add_item.html", ctx, 422)
    set_flash(request, "Added." if len(filled) == 1 else f"Added {len(filled)} entries.")
    return redirect("/profile")


@router.post("/profile/wipe")
async def wipe(request: Request, confirm: str = Form("")) -> Response:
    if confirm.strip() != "DELETE":
        return error_page(
            request, ProfileValidationError("Type DELETE to confirm wiping your profile.")
        )
    profile_service(request).store.wipe(confirm=True)
    set_flash(request, "Your profile was deleted.")
    return redirect("/profile")
