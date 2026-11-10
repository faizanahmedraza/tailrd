"""Photo and signature handling. Local only: nothing in here talks to an LLM or the network."""

from __future__ import annotations

import base64
import binascii
import io
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageOps, UnidentifiedImageError

from tailrd.errors import UnsupportedFileError
from tailrd.fsutil import write_atomic

PHOTO_RATIO = 3 / 4  # width / height
PHOTO_SIZE = (450, 600)  # about 300 dpi at 3.5 x 4.5 cm with room to spare
MIN_PHOTO_SIZE = (300, 400)
MAX_PHOTO_BYTES = 150 * 1024
MAX_PIXELS = 40_000_000
SIGNATURE_MAX_WIDTH = 900
PHOTO_NAME = "photo.jpg"
SIGNATURE_NAME = "signature.png"
Image.MAX_IMAGE_PIXELS = MAX_PIXELS


@dataclass(frozen=True)
class CropBox:
    """Crop region as fractions (0 to 1) of the image as it looks after rotation."""

    x: float
    y: float
    w: float
    h: float


def _detect_kind(data: bytes) -> str:
    if data.startswith(b"\xff\xd8\xff"):
        return "jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    raise UnsupportedFileError("Please upload a JPEG, PNG or WebP image.")


def _open(data: bytes, max_bytes: int, kinds: set[str]) -> Image.Image:
    if not data:
        raise UnsupportedFileError("The image file is empty.")
    if len(data) > max_bytes:
        raise UnsupportedFileError(f"The image is larger than {max_bytes // (1024 * 1024)} MB.")
    kind = _detect_kind(data)
    if kind not in kinds:
        raise UnsupportedFileError("This image type is not allowed here.")
    try:
        image = Image.open(io.BytesIO(data))
        image.load()
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError, ValueError) as exc:
        raise UnsupportedFileError(
            "This image could not be read. Try another file.", detail=str(exc)
        ) from exc
    return image


def _flatten(image: Image.Image) -> Image.Image:
    if image.mode in ("RGBA", "LA") or "transparency" in image.info:
        rgba = image.convert("RGBA")
        base = Image.new("RGB", rgba.size, (255, 255, 255))
        base.paste(rgba, mask=rgba.getchannel("A"))
        return base
    return image.convert("RGB")


def _crop_to_ratio(image: Image.Image, crop: CropBox | None) -> Image.Image:
    width, height = image.size
    if crop is None:
        box_w, box_h, left, top = float(width), float(height), 0.0, 0.0
    else:
        left, top = crop.x * width, crop.y * height
        box_w, box_h = crop.w * width, crop.h * height
        if (
            box_w <= 0
            or box_h <= 0
            or left < 0
            or top < 0
            or left + box_w > width + 1
            or top + box_h > height + 1
        ):
            raise UnsupportedFileError("The crop area is outside the image.")
    # Force exactly 3:4 around the centre of the chosen area.
    if box_w / box_h > PHOTO_RATIO:
        new_w = box_h * PHOTO_RATIO
        left += (box_w - new_w) / 2
        box_w = new_w
    else:
        new_h = box_w / PHOTO_RATIO
        top += (box_h - new_h) / 2
        box_h = new_h
    return image.crop((round(left), round(top), round(left + box_w), round(top + box_h)))


def process_photo(
    data: bytes, crop: CropBox | None = None, *, max_bytes: int = 5 * 1024 * 1024
) -> bytes:
    """Validate, rotate by EXIF, crop to 3:4, strip metadata, resize and compress to a small JPEG."""
    image = ImageOps.exif_transpose(_open(data, max_bytes, {"jpeg", "png", "webp"}))
    if image.width < MIN_PHOTO_SIZE[0] or image.height < MIN_PHOTO_SIZE[1]:
        raise UnsupportedFileError(
            f"The photo is too small. Use one that is at least {MIN_PHOTO_SIZE[0]} x {MIN_PHOTO_SIZE[1]} pixels."
        )
    cropped = _crop_to_ratio(_flatten(image), crop)
    if cropped.width > PHOTO_SIZE[0]:
        cropped = cropped.resize(PHOTO_SIZE, Image.Resampling.LANCZOS)
    clean = Image.new("RGB", cropped.size)
    clean.paste(cropped)  # a new image carries no EXIF, GPS or device data
    for quality in (88, 82, 76, 70, 62, 55):
        buffer = io.BytesIO()
        clean.save(buffer, "JPEG", quality=quality, optimize=True)
        if buffer.tell() <= MAX_PHOTO_BYTES:
            return buffer.getvalue()
    raise UnsupportedFileError("The photo could not be compressed enough. Try a simpler image.")


def process_signature(data: bytes, *, max_bytes: int = 2 * 1024 * 1024) -> bytes:
    """Transparent, trimmed PNG. Photos or scans on white paper get their background removed."""
    image = _open(data, max_bytes, {"png", "jpeg", "webp"}).convert("RGBA")
    alpha = image.getchannel("A")
    if alpha.getextrema()[0] == 255:  # no transparency: treat near-white as paper
        gray = image.convert("L")
        # Darker pixels keep more ink; paper (>= 235) disappears with a soft edge.
        new_alpha = gray.point(lambda v: 0 if v >= 235 else min(255, int((235 - v) * 255 / 120)))
        image.putalpha(new_alpha)
    bbox = image.getchannel("A").point(lambda v: 255 if v > 12 else 0).getbbox()
    if bbox is None:
        raise UnsupportedFileError(
            "No signature was found in this image. Use dark ink on a light background."
        )
    pad = 2
    box = (
        max(0, bbox[0] - pad),
        max(0, bbox[1] - pad),
        min(image.width, bbox[2] + pad),
        min(image.height, bbox[3] + pad),
    )
    image = image.crop(box)
    if image.width > SIGNATURE_MAX_WIDTH:
        ratio = SIGNATURE_MAX_WIDTH / image.width
        image = image.resize(
            (SIGNATURE_MAX_WIDTH, max(1, round(image.height * ratio))), Image.Resampling.LANCZOS
        )
    buffer = io.BytesIO()
    image.save(buffer, "PNG", optimize=True)
    return buffer.getvalue()


def decode_data_url(url: str, *, max_bytes: int = 2 * 1024 * 1024) -> bytes:
    """PNG bytes from a canvas data URL."""
    prefix = "data:image/png;base64,"
    if not url.startswith(prefix):
        raise UnsupportedFileError("The drawn signature could not be read.")
    try:
        data = base64.b64decode(url[len(prefix) :], validate=True)
    except (binascii.Error, ValueError) as exc:
        raise UnsupportedFileError("The drawn signature could not be read.") from exc
    if len(data) > max_bytes:
        raise UnsupportedFileError("The drawn signature is too large.")
    return data


def save_asset(assets_dir: Path, name: str, data: bytes) -> Path:
    path = assets_dir / name
    write_atomic(path, data)
    return path


def remove_asset(assets_dir: Path, name: str) -> None:
    (assets_dir / name).unlink(missing_ok=True)
