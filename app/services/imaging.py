"""Normalize images, hash them, and write small WebP thumbnails."""

from __future__ import annotations

from io import BytesIO
from pathlib import Path

from PIL import Image, ImageOps, UnidentifiedImageError
import imagehash

from app.services.hashes import to_signed


class ImageDecodeError(Exception):
    pass


def load_rgb(data: bytes, *, max_px: int) -> Image.Image:
    try:
        image = Image.open(BytesIO(data))
        image = ImageOps.exif_transpose(image)
        if image.mode not in {"RGB", "L"}:
            image = image.convert("RGB")
        elif image.mode == "L":
            image = image.convert("RGB")
        image.thumbnail((max_px, max_px))
        return image
    except (UnidentifiedImageError, OSError) as exc:
        raise ImageDecodeError("Downloaded file is not a readable image") from exc


def compute_hashes(image: Image.Image) -> tuple[int, int]:
    perceptual = int(str(imagehash.phash(image)), 16)
    difference = int(str(imagehash.dhash(image)), 16)
    return to_signed(perceptual), to_signed(difference)


def thumbnail_bytes(image: Image.Image, *, max_px: int) -> bytes:
    thumb = image.copy()
    thumb.thumbnail((max_px, max_px))
    buffer = BytesIO()
    thumb.save(buffer, format="WEBP", quality=70, method=1)
    return buffer.getvalue()


def write_thumbnail(image: Image.Image, path: Path, *, max_px: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(thumbnail_bytes(image, max_px=max_px))


def extract_ocr(image: Image.Image) -> str | None:
    import pytesseract

    text = pytesseract.image_to_string(image).strip()
    return text or None
