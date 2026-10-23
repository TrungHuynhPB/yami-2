"""Shared URL cache on the data volume.

A hit keeps the downloaded bytes, both hashes, and the WebP thumbnail, so a
later session can skip the network. Entries are removed oldest-first once the
disk that holds the cache is at least 90% full. Reading an entry does not
change its age.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import threading
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

_evict_lock = threading.Lock()
_key_guard = threading.Lock()
_key_locks: dict[str, threading.Lock] = {}


def cache_dir_for(data_dir: Path) -> Path:
    return data_dir.parent / "cache"


def cache_key(url: str) -> str:
    return hashlib.sha256(url.encode()).hexdigest()[:32]


@dataclass(frozen=True)
class CachedCreative:
    media_type: str
    phash: int
    dhash: int
    ocr_text: str | None
    thumbnail: bytes


def disk_used_ratio(path: Path) -> float:
    target = path if path.exists() else path.parent
    usage = shutil.disk_usage(target)
    if usage.total <= 0:
        return 0.0
    return usage.used / usage.total


def lookup(cache_dir: Path, url: str) -> CachedCreative | None:
    entry = cache_dir / cache_key(url)
    with _lock_for(entry.name):
        meta_path = entry / "meta.json"
        thumb_path = entry / "thumb.webp"
        if not meta_path.is_file() or not thumb_path.is_file():
            return None
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            thumbnail = thumb_path.read_bytes()
        except (OSError, json.JSONDecodeError, UnicodeError):
            return None
        phash = meta.get("phash")
        dhash = meta.get("dhash")
        if not isinstance(phash, int) or not isinstance(dhash, int) or not thumbnail:
            return None
        ocr = meta.get("ocr_text")
        return CachedCreative(
            media_type=str(meta.get("media_type") or "image"),
            phash=phash,
            dhash=dhash,
            ocr_text=ocr if isinstance(ocr, str) else None,
            thumbnail=thumbnail,
        )


def store(
    cache_dir: Path,
    url: str,
    *,
    body: bytes,
    thumbnail: bytes,
    media_type: str,
    phash: int,
    dhash: int,
    ocr_text: str | None,
    high_water: float = 0.90,
    usage: Callable[[Path], float] = disk_used_ratio,
) -> None:
    """Save one creative, then drop the oldest entries while the disk is too full."""
    key = cache_key(url)
    cache_dir.mkdir(parents=True, exist_ok=True)
    staging = cache_dir / f".{key}.tmp"
    with _lock_for(key):
        if staging.exists():
            shutil.rmtree(staging, ignore_errors=True)
        staging.mkdir(parents=True)
        (staging / "body.bin").write_bytes(body)
        (staging / "thumb.webp").write_bytes(thumbnail)
        (staging / "meta.json").write_text(
            json.dumps(
                {
                    "media_type": media_type,
                    "phash": phash,
                    "dhash": dhash,
                    "ocr_text": ocr_text,
                }
            ),
            encoding="utf-8",
        )
        destination = cache_dir / key
        with _evict_lock:
            evict_oldest(cache_dir, high_water=high_water, usage=usage, protect=key)
            if destination.exists():
                shutil.rmtree(destination)
            staging.rename(destination)
            evict_oldest(cache_dir, high_water=high_water, usage=usage, protect=key)


def evict_oldest(
    cache_dir: Path,
    *,
    high_water: float = 0.90,
    usage: Callable[[Path], float] = disk_used_ratio,
    protect: str | None = None,
) -> int:
    """Delete oldest cache folders until disk use is under ``high_water``."""
    if not cache_dir.exists():
        return 0
    removed = 0
    skipped: set[str] = set()
    while usage(cache_dir) >= high_water:
        oldest = _oldest_entry(cache_dir, protect=protect, skip=skipped)
        if oldest is None:
            break
        shutil.rmtree(oldest, ignore_errors=True)
        if oldest.exists():
            skipped.add(oldest.name)
            continue
        removed += 1
    return removed


def _oldest_entry(cache_dir: Path, *, protect: str | None, skip: set[str] | None = None) -> Path | None:
    ignored = skip or set()
    candidates: list[tuple[float, str, Path]] = []
    for child in cache_dir.iterdir():
        if not child.is_dir() or child.name.startswith("."):
            continue
        if child.name == protect or child.name in ignored:
            continue
        try:
            modified = child.stat().st_mtime
        except OSError:
            continue
        candidates.append((modified, child.name, child))
    if not candidates:
        return None
    candidates.sort()
    return candidates[0][2]


def _lock_for(key: str) -> threading.Lock:
    with _key_guard:
        lock = _key_locks.get(key)
        if lock is None:
            lock = threading.Lock()
            _key_locks[key] = lock
        return lock
