"""Photo and signature pages. Files stay in data/profile/assets and are never sent anywhere."""

from __future__ import annotations

from fastapi import APIRouter, File, Form, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse, Response

from tailrd.api.routes_profile import error_page, profile_service, redirect, render_page, set_flash
from tailrd.errors import TailrdError, UnsupportedFileError
from tailrd.models.profile import Profile
from tailrd.profile.assets import (
    PHOTO_NAME,
    SIGNATURE_NAME,
    CropBox,
    decode_data_url,
    process_photo,
    process_signature,
    remove_asset,
    save_asset,
)

router = APIRouter()


def _set(request: Request, **fields: str | None) -> None:
    service = profile_service(request)
    profile = service.store.load() or Profile()
    for name, value in fields.items():
        setattr(profile.personal, name, value)
    service.store.save(profile)


def _fraction(value: str) -> float:
    try:
        return float(value)
    except ValueError as exc:
        raise UnsupportedFileError("The crop area is not valid.") from exc


@router.get("/profile/assets", response_class=HTMLResponse)
async def assets_page(request: Request) -> Response:
    service = profile_service(request)
    profile = service.store.load()
    flash = getattr(request.app.state, "flash", None)
    request.app.state.flash = None
    photo = bool(
        profile
        and profile.personal.photo_file
        and (service.store.assets_dir / PHOTO_NAME).is_file()
    )
    signature = bool(
        profile
        and profile.personal.signature_file
        and (service.store.assets_dir / SIGNATURE_NAME).is_file()
    )
    return render_page(
        request, "assets.html", {"photo": photo, "signature": signature, "flash": flash}
    )


@router.get("/profile/assets/photo")
async def photo_file(request: Request) -> Response:
    path = profile_service(request).store.assets_dir / PHOTO_NAME
    if not path.is_file():
        return Response(status_code=404)
    return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "no-store"})


@router.get("/profile/assets/signature")
async def signature_file(request: Request) -> Response:
    path = profile_service(request).store.assets_dir / SIGNATURE_NAME
    if not path.is_file():
        return Response(status_code=404)
    return FileResponse(path, media_type="image/png", headers={"Cache-Control": "no-store"})


@router.post("/profile/assets/photo")
async def upload_photo(
    request: Request,
    file: UploadFile = File(...),
    cx: str = Form(""),
    cy: str = Form(""),
    cw: str = Form(""),
    ch: str = Form(""),
) -> Response:
    service = profile_service(request)
    limit = service.settings.max_photo_upload_bytes
    try:
        data = await file.read(limit + 1)
        crop = (
            CropBox(_fraction(cx), _fraction(cy), _fraction(cw), _fraction(ch))
            if cx and cw
            else None
        )
        save_asset(service.store.assets_dir, PHOTO_NAME, process_photo(data, crop, max_bytes=limit))
        _set(request, photo_file=PHOTO_NAME)
    except TailrdError as exc:
        return error_page(request, exc, "/profile/assets")
    set_flash(request, "Photo saved. It is only used on documents you choose to include it on.")
    return redirect("/profile/assets")


@router.post("/profile/assets/signature")
async def upload_signature(
    request: Request, file: UploadFile | None = File(None), drawn: str = Form("")
) -> Response:
    service = profile_service(request)
    limit = service.settings.max_signature_upload_bytes
    try:
        if drawn:
            data = decode_data_url(drawn, max_bytes=limit)
        elif file is not None and file.filename:
            data = await file.read(limit + 1)
        else:
            raise UnsupportedFileError("Draw your signature or choose an image file.")
        save_asset(
            service.store.assets_dir, SIGNATURE_NAME, process_signature(data, max_bytes=limit)
        )
        _set(request, signature_file=SIGNATURE_NAME)
    except TailrdError as exc:
        return error_page(request, exc, "/profile/assets")
    set_flash(request, "Signature saved.")
    return redirect("/profile/assets")


@router.post("/profile/assets/{kind}/delete")
async def delete_asset(request: Request, kind: str) -> Response:
    if kind not in ("photo", "signature"):
        return RedirectResponse("/profile/assets", status_code=303)
    service = profile_service(request)
    name, field = (
        (PHOTO_NAME, "photo_file") if kind == "photo" else (SIGNATURE_NAME, "signature_file")
    )
    remove_asset(service.store.assets_dir, name)
    if service.store.exists():
        _set(request, **{field: None})
    set_flash(request, f"The {kind} was deleted.")
    return redirect("/profile/assets")
