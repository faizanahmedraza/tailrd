import base64
import io

import pytest
from PIL import Image, ImageDraw

from tailrd.errors import UnsupportedFileError
from tailrd.profile.assets import (
    MAX_PHOTO_BYTES,
    PHOTO_RATIO,
    CropBox,
    decode_data_url,
    process_photo,
    process_signature,
)


def jpeg(
    size=(800, 1000), color=(120, 90, 60), exif_orientation: int | None = None, noise: bool = False
) -> bytes:  # type: ignore[no-untyped-def]
    img = Image.new("RGB", size, color)
    if noise:
        px = img.load()
        for x in range(0, size[0], 2):
            for y in range(0, size[1], 2):
                px[x, y] = ((x * 7) % 255, (y * 13) % 255, (x * y) % 255)  # type: ignore[index]
    buf = io.BytesIO()
    exif = Image.Exif()
    if exif_orientation:
        exif[0x0112] = exif_orientation
    exif[0x010F] = "SecretPhone Inc"  # device data that must not survive
    img.save(buf, "JPEG", exif=exif.tobytes())
    return buf.getvalue()


def open_bytes(data: bytes) -> Image.Image:
    return Image.open(io.BytesIO(data))


def test_photo_is_cropped_to_3_by_4_compressed_and_stripped() -> None:
    out = process_photo(jpeg(size=(2000, 1500), noise=True))
    img = open_bytes(out)
    assert abs(img.width / img.height - PHOTO_RATIO) < 0.01 and img.width <= 450
    assert len(out) <= MAX_PHOTO_BYTES
    assert img.format == "JPEG" and not img.getexif()
    assert b"SecretPhone" not in out


def test_explicit_crop_is_respected_and_forced_to_ratio() -> None:
    img = Image.new("RGB", (1000, 1000), (255, 255, 255))
    ImageDraw.Draw(img).rectangle((600, 100, 900, 500), fill=(255, 0, 0))
    buf = io.BytesIO()
    img.save(buf, "PNG")
    out = open_bytes(process_photo(buf.getvalue(), CropBox(0.55, 0.05, 0.4, 0.5)))
    assert abs(out.width / out.height - PHOTO_RATIO) < 0.01
    cx, cy = out.width // 2, out.height // 2
    assert (
        out.getpixel((cx, cy))[0] > 200 and out.getpixel((cx, cy))[1] < 80
    )  # red box in the middle


def test_exif_rotation_is_applied() -> None:
    wide = jpeg(size=(1000, 800), exif_orientation=6)  # rotate 90 degrees: becomes 800 x 1000
    out = open_bytes(process_photo(wide))
    assert out.height > out.width


@pytest.mark.parametrize(
    ("data", "message"),
    [
        (b"", "empty"),
        (b"GIF89a" + b"0" * 50, "JPEG, PNG or WebP"),
        (b"%PDF-1.4 not an image", "JPEG, PNG or WebP"),
        (b"\xff\xd8\xff garbage garbage", "could not be read"),
    ],
)
def test_bad_files_are_rejected(data: bytes, message: str) -> None:
    with pytest.raises(UnsupportedFileError, match=message):
        process_photo(data)


def test_size_limits() -> None:
    with pytest.raises(UnsupportedFileError, match="larger than"):
        process_photo(jpeg(), max_bytes=100)
    with pytest.raises(UnsupportedFileError, match="too small"):
        process_photo(jpeg(size=(100, 120)))
    with pytest.raises(UnsupportedFileError, match="outside the image"):
        process_photo(jpeg(), CropBox(0.8, 0.8, 0.5, 0.5))


def test_transparent_signature_is_trimmed() -> None:
    img = Image.new("RGBA", (900, 300), (0, 0, 0, 0))
    ImageDraw.Draw(img).line([(100, 150), (400, 120), (700, 180)], fill=(10, 10, 90, 255), width=6)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    out = open_bytes(process_signature(buf.getvalue()))
    assert out.mode == "RGBA" and out.width < 700 and out.height < 120
    assert out.getchannel("A").getextrema()[0] == 0  # still transparent around the ink


def test_scanned_signature_on_white_paper_gets_a_transparent_background() -> None:
    img = Image.new("RGB", (800, 300), (250, 250, 248))
    ImageDraw.Draw(img).line([(80, 200), (300, 90), (520, 210)], fill=(30, 30, 100), width=7)
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=92)
    out = open_bytes(process_signature(buf.getvalue()))
    assert out.mode == "RGBA" and out.width < 520
    alphas = list(out.getchannel("A").tobytes())
    assert min(alphas) == 0 and max(alphas) > 200
    assert sum(a == 0 for a in alphas) / len(alphas) > 0.4  # most of the box is see-through paper


def test_blank_image_is_not_a_signature() -> None:
    buf = io.BytesIO()
    Image.new("RGB", (400, 200), (255, 255, 255)).save(buf, "PNG")
    with pytest.raises(UnsupportedFileError, match="No signature"):
        process_signature(buf.getvalue())


def test_large_signature_is_downscaled() -> None:
    img = Image.new("RGBA", (3000, 600), (0, 0, 0, 0))
    ImageDraw.Draw(img).rectangle((10, 10, 2990, 590), outline=(0, 0, 0, 255), width=8)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    assert open_bytes(process_signature(buf.getvalue(), max_bytes=10_000_000)).width <= 900


def test_data_url_decoding() -> None:
    buf = io.BytesIO()
    Image.new("RGBA", (10, 10), (0, 0, 0, 255)).save(buf, "PNG")
    url = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()
    assert decode_data_url(url) == buf.getvalue()
    for bad in ("data:text/html;base64,AAAA", "data:image/png;base64,@@@", "nonsense"):
        with pytest.raises(UnsupportedFileError):
            decode_data_url(bad)
    with pytest.raises(UnsupportedFileError, match="too large"):
        decode_data_url(url, max_bytes=5)
