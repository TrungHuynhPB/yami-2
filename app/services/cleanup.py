"""Delete temporary session data."""

from __future__ import annotations

import uuid
from datetime import timedelta

import structlog
from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.status import SessionStatus
from app.core.time import utcnow
from app.db.models import Asset, Group, ManualDecision, Session
from app.services.storage import orphan_directories, remove_session_dir

log = structlog.get_logger()


async def purge_session(db: AsyncSession, session_id: uuid.UUID, settings: Settings) -> None:
    session = await db.get(Session, session_id)
    if session is not None:
        await db.execute(update(Group).where(Group.session_id == session_id).values(representative_asset_id=None))
        await db.execute(update(Asset).where(Asset.session_id == session_id).values(group_id=None))
        await db.execute(delete(ManualDecision).where(ManualDecision.session_id == session_id))
        await db.execute(delete(Asset).where(Asset.session_id == session_id))
        await db.execute(delete(Group).where(Group.session_id == session_id))
        await db.execute(delete(Session).where(Session.id == session_id))
        await db.commit()
    remove_session_dir(settings.data_dir, session_id)
    log.info("session_purged", session_id=str(session_id))


async def drop_idle_sessions(db: AsyncSession, settings: Settings) -> int:
    """Delete sessions with no activity for presence_timeout_seconds. The shared URL cache stays."""
    cutoff = utcnow() - timedelta(seconds=settings.presence_timeout_seconds)
    idle = list((await db.scalars(select(Session).where(Session.last_activity_at <= cutoff))).all())
    removed = 0
    for session in idle:
        await purge_session(db, session.id, settings)
        removed += 1
    return removed


async def sweep(db: AsyncSession, settings: Settings) -> int:
    now = utcnow()
    removed = await drop_idle_sessions(db, settings)
    expired = list(
        (
            await db.scalars(
                select(Session).where((Session.expires_at <= now) | (Session.status == SessionStatus.EXPIRED))
            )
        ).all()
    )
    for session in expired:
        await purge_session(db, session.id, settings)
        removed += 1
    live_ids = {str(session_id) for session_id in (await db.scalars(select(Session.id))).all()}
    for directory in orphan_directories(
        settings.data_dir,
        live_ids,
        now=now,
        ttl=timedelta(hours=settings.session_ttl_hours),
    ):
        try:
            uuid.UUID(directory.name)
        except ValueError:
            continue
        remove_session_dir(settings.data_dir, uuid.UUID(directory.name))
        removed += 1
        log.info("orphan_directory_removed", path=str(directory))
    return removed


async def open_session_ids(db: AsyncSession) -> list[uuid.UUID]:
    rows = await db.scalars(
        select(Session.id).where(
            Session.status.in_(
                [SessionStatus.CREATED, SessionStatus.PARSING, SessionStatus.PROCESSING, SessionStatus.GROUPING]
            ),
            Session.expires_at > func.now(),
        )
    )
    return list(rows.all())
