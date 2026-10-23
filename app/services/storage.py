"""Per-session temporary directories."""

from __future__ import annotations

import shutil
import uuid
from datetime import datetime, timedelta
from pathlib import Path


def session_root(data_dir: Path, session_id: uuid.UUID) -> Path:
    return data_dir / str(session_id)


def ensure_layout(root: Path) -> None:
    for name in ("media", "thumbnails", "exports"):
        (root / name).mkdir(parents=True, exist_ok=True)


def directory_size(root: Path) -> int:
    if not root.exists():
        return 0
    total = 0
    for path in root.rglob("*"):
        if path.is_file():
            total += path.stat().st_size
    return total


def remove_session_dir(data_dir: Path, session_id: uuid.UUID) -> None:
    base = data_dir.resolve()
    root = session_root(data_dir, session_id).resolve()
    if root == base or not root.is_relative_to(base):
        raise RuntimeError("Refusing to delete a path outside the data directory")
    if root.exists():
        shutil.rmtree(root)


def orphan_directories(
    data_dir: Path,
    live_ids: set[str],
    *,
    now: datetime,
    ttl: timedelta,
) -> list[Path]:
    if not data_dir.exists():
        return []
    doomed: list[Path] = []
    for child in data_dir.iterdir():
        if not child.is_dir() or child.name in live_ids:
            continue
        modified = datetime.fromtimestamp(child.stat().st_mtime, tz=now.tzinfo)
        if now - modified >= ttl:
            doomed.append(child)
    return doomed
