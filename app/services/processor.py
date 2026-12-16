"""Download a creative, then hash it on a separate CPU pool.

``fetch_asset`` only resolves the URL and reads bytes. pHash, dHash, the WebP
thumbnail, OCR, and a video frame stay in ``hash_asset`` so they do not hold
a download slot or the thread pool used for DNS checks.
"""

from __future__ import annotations

import asyncio
import subprocess
import tempfile
import uuid
from concurrent.futures import Executor
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image

from app.core.errors import RetrievalFailure
from app.core.status import RetrievalStatus
from app.retrieval.http import HttpFetcher
from app.retrieval.registry import resolver_for
from app.retrieval.result import ResolveResult
from app.services.imaging import (
    ImageDecodeError,
    compute_hashes,
    extract_ocr,
    load_rgb,
    thumbnail_bytes,
)
from app.services.storage import ensure_layout, session_root

DISK_FULL = "Session disk limit reached"


@dataclass
class ProcessOutcome:
    asset_id: uuid.UUID
    status: str
    error: str | None = None
    media_type: str = "unknown"
    phash: int | None = None
    dhash: int | None = None
    thumbnail_path: str | None = None
    ocr_text: str | None = None


@dataclass
class Download:
    """Bytes from the network, with no decoded image yet."""

    outcome: ProcessOutcome | None = None
    body: bytes | None = None
    content_type: str = ""
    remaining_urls: list[str] = field(default_factory=list)
    is_video: bool = False


@dataclass
class _Hashed:
    media_type: str
    phash: int
    dhash: int
    payload: bytes
    ocr_text: str | None


class DiskBudget:
    """Shared byte counter so parallel downloads stop at the session cap."""

    def __init__(self, used: int, limit: int) -> None:
        self._used = used
        self._limit = limit
        self._exhausted = used >= limit
        self._lock = asyncio.Lock()

    @property
    def exhausted(self) -> bool:
        return self._exhausted

    async def reserve(self, nbytes: int) -> bool:
        async with self._lock:
            if self._used + nbytes > self._limit:
                self._exhausted = True
                return False
            self._used += nbytes
            self._exhausted = self._used >= self._limit
            return True


class _Placeholder(Exception):
    """The downloaded image is a tiny stand-in and another URL remains."""


async def fetch_asset(
    *,
    asset_id: uuid.UUID,
    source_url: str,
    platform: str,
    fetcher: HttpFetcher,
    disk: DiskBudget,
    pending_urls: list[str] | None = None,
) -> Download:
    """Resolve the URL and download bytes. Does not decode or hash."""
    if disk.exhausted:
        return Download(
            outcome=ProcessOutcome(asset_id=asset_id, status=RetrievalStatus.FAILED, error=DISK_FULL)
        )
    if pending_urls is not None:
        return await _take_first(asset_id, fetcher, pending_urls, video_url=None)

    try:
        resolved = await resolver_for(platform).resolve(source_url, fetcher)
    except Exception as exc:
        return Download(
            outcome=ProcessOutcome(asset_id=asset_id, status=RetrievalStatus.FAILED, error=str(exc))
        )
    if resolved.status != RetrievalStatus.OK:
        return Download(
            outcome=ProcessOutcome(
                asset_id=asset_id,
                status=resolved.status,
                error=resolved.error,
                media_type=resolved.media_type,
            )
        )
    if not resolved.image_urls and resolved.image_bytes is None and not resolved.video_url:
        return Download(
            outcome=ProcessOutcome(
                asset_id=asset_id,
                status=RetrievalStatus.OK,
                media_type=resolved.media_type or "video",
            )
        )
    return await _bodies_for(asset_id, resolved, fetcher)


async def hash_asset(
    download: Download,
    *,
    asset_id: uuid.UUID,
    session_id: uuid.UUID,
    data_dir: Path,
    ocr_enabled: bool,
    hash_max_px: int,
    thumbnail_max_px: int,
    disk: DiskBudget,
    executor: Executor,
) -> ProcessOutcome | None:
    """Decode, hash, and write the WebP. None means try the next image URL."""
    body = download.body
    if download.outcome is not None or body is None:
        return download.outcome

    root = session_root(data_dir, session_id)
    ensure_layout(root)
    loop = asyncio.get_running_loop()
    try:
        hashed = await loop.run_in_executor(
            executor,
            _hash_bytes,
            body,
            download.content_type,
            download.is_video,
            bool(download.remaining_urls),
            ocr_enabled,
            hash_max_px,
            thumbnail_max_px,
        )
    except _Placeholder:
        return None
    except ImageDecodeError as exc:
        return ProcessOutcome(asset_id=asset_id, status=RetrievalStatus.FAILED, error=str(exc), media_type="image")
    except FileNotFoundError:
        return ProcessOutcome(
            asset_id=asset_id,
            status=RetrievalStatus.FAILED,
            error="ffmpeg is not installed, so this video could not be read",
            media_type="video",
        )
    except subprocess.CalledProcessError:
        return ProcessOutcome(
            asset_id=asset_id,
            status=RetrievalStatus.FAILED,
            error="Could not read a frame from this video",
            media_type="video",
        )
    except Exception as exc:
        return ProcessOutcome(
            asset_id=asset_id,
            status=RetrievalStatus.FAILED,
            error=f"Could not read the media: {exc}",
            media_type="video" if download.is_video else "image",
        )

    if not await disk.reserve(len(hashed.payload)):
        return ProcessOutcome(
            asset_id=asset_id,
            status=RetrievalStatus.FAILED,
            error=DISK_FULL,
            media_type=hashed.media_type,
        )
    thumbnail = root / "thumbnails" / f"{asset_id}.webp"
    await loop.run_in_executor(executor, thumbnail.write_bytes, hashed.payload)
    return ProcessOutcome(
        asset_id=asset_id,
        status=RetrievalStatus.OK,
        media_type=hashed.media_type,
        phash=hashed.phash,
        dhash=hashed.dhash,
        thumbnail_path=str(thumbnail.resolve()),
        ocr_text=hashed.ocr_text,
    )


def _hash_bytes(
    body: bytes,
    content_type: str,
    is_video: bool,
    more_urls: bool,
    ocr_enabled: bool,
    hash_max_px: int,
    thumbnail_max_px: int,
) -> _Hashed:
    """CPU work for one download. Runs only on the hash pool."""
    media_type = "image"
    if is_video or _looks_like_video(content_type, body):
        image = _frame_from_video(body, hash_max_px)
        media_type = "video"
    else:
        image = load_rgb(body, max_px=hash_max_px)
        if more_urls and image.width < 200 and image.height < 200:
            raise _Placeholder()
    phash, dhash = compute_hashes(image)
    payload = thumbnail_bytes(image, max_px=thumbnail_max_px)
    text = _ocr(image) if ocr_enabled else None
    return _Hashed(media_type=media_type, phash=phash, dhash=dhash, payload=payload, ocr_text=text)


def _ocr(image: Image.Image) -> str | None:
    try:
        return extract_ocr(image)
    except Exception:
        return None


async def _bodies_for(asset_id: uuid.UUID, resolved: ResolveResult, fetcher: HttpFetcher) -> Download:
    if resolved.image_bytes is not None:
        return Download(body=resolved.image_bytes, content_type="image/jpeg")
    urls = list(resolved.image_urls)
    if resolved.video_url:
        urls.append(resolved.video_url)
    if not urls:
        return Download(
            outcome=ProcessOutcome(
                asset_id=asset_id,
                status=RetrievalStatus.FAILED,
                error="No media URL was found",
            )
        )
    return await _take_first(asset_id, fetcher, urls, video_url=resolved.video_url)


async def _take_first(
    asset_id: uuid.UUID,
    fetcher: HttpFetcher,
    urls: list[str],
    *,
    video_url: str | None,
) -> Download:
    last = RetrievalFailure(RetrievalStatus.FAILED, "No usable image")
    for index, url in enumerate(urls):
        try:
            fetched = await fetcher.get(url)
        except RetrievalFailure as exc:
            last = exc
            continue
        return Download(
            body=fetched.body,
            content_type=fetched.content_type,
            remaining_urls=urls[index + 1 :],
            is_video=url == video_url or _looks_like_video(fetched.content_type, fetched.body),
        )
    return Download(
        outcome=ProcessOutcome(asset_id=asset_id, status=last.status, error=last.message)
    )


def _looks_like_video(content_type: str, body: bytes) -> bool:
    if content_type.startswith("video/"):
        return True
    if body.startswith(b"\x1a\x45\xdf\xa3"):
        return True
    return len(body) >= 8 and body[4:8] == b"ftyp"


def _frame_from_video(body: bytes, hash_max_px: int) -> Image.Image:
    with tempfile.TemporaryDirectory() as directory:
        source = Path(directory) / "source.bin"
        frame = Path(directory) / "frame.jpg"
        source.write_bytes(body)
        subprocess.run(
            ["ffmpeg", "-y", "-i", str(source), "-frames:v", "1", "-q:v", "3", str(frame)],
            check=True,
            capture_output=True,
        )
        with Image.open(frame) as image:
            rgb = image.convert("RGB")
        rgb.thumbnail((hash_max_px, hash_max_px))
        return rgb
