"""Accept a spreadsheet and queue it for parsing."""

from __future__ import annotations

import tempfile
from datetime import timedelta
from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import AppError
from app.core.status import SessionStatus
from app.core.time import utcnow
from app.db.models import Session
from app.services.parsing import TablePreview, columns_match, preview_table
from app.services.queue import enqueue
from app.services.storage import ensure_layout, session_root


def _safe_filename(name: str) -> str:
    base = Path(name).name.replace("\x00", "").strip()
    return (base or "upload")[:512]


def _checked_upload(filename: str, data: bytes, settings: Settings) -> tuple[str, str]:
    safe_name = _safe_filename(filename)
    suffix = Path(safe_name).suffix.lower()
    if suffix not in {".csv", ".xlsx", ".xlsm", ".json"}:
        raise AppError("Upload a .csv, .xlsx, or .json file", 400)
    if not data:
        raise AppError("File is empty", 400)
    if len(data) > settings.max_upload_bytes:
        raise AppError("File exceeds the upload size limit", 413)
    return safe_name, suffix


def _column_name(value: str | None) -> str | None:
    cleaned = (value or "").strip()
    if not cleaned:
        return None
    return cleaned[:256]


def inspect_upload(*, filename: str, data: bytes, settings: Settings) -> TablePreview:
    _safe_name, suffix = _checked_upload(filename, data, settings)
    with tempfile.TemporaryDirectory() as temporary:
        path = Path(temporary) / f"upload{suffix}"
        path.write_bytes(data)
        try:
            return preview_table(path)
        except ValueError as exc:
            raise AppError(str(exc), 400) from exc


async def create_from_upload(
    db: AsyncSession,
    redis,
    *,
    filename: str,
    data: bytes,
    settings: Settings,
    url_column: str | None = None,
    brand_column: str | None = None,
) -> Session:
    safe_name, suffix = _checked_upload(filename, data, settings)
    chosen_url = _column_name(url_column)
    chosen_brand = _column_name(brand_column)
    if columns_match(chosen_url, chosen_brand):
        raise AppError("Choose different URL and brand columns", 400)
    now = utcnow()
    session = Session(
        status=SessionStatus.CREATED,
        filename=safe_name,
        url_column=chosen_url,
        brand_column=chosen_brand,
        last_activity_at=now,
        expires_at=now + timedelta(hours=settings.session_ttl_hours),
        created_at=now,
        updated_at=now,
    )
    db.add(session)
    await db.flush()
    root = session_root(settings.data_dir, session.id)
    ensure_layout(root)
    source = root / f"source{suffix}"
    try:
        source.write_bytes(data)
    except OSError as exc:
        await db.rollback()
        raise AppError("Could not store the upload", 500) from exc
    session.source_path = str(source)
    await db.commit()
    await db.refresh(session)
    await enqueue(redis, session.id)
    return session
