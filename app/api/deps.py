import uuid

from fastapi import Request
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, settings
from app.core.errors import AppError
from app.core.status import SessionStatus
from app.core.time import utcnow
from app.db.models import Session
from app.services.cleanup import purge_session


def get_redis(request: Request) -> Redis:
    return request.app.state.redis


async def load_active_session(db: AsyncSession, session_id: uuid.UUID, config: Settings | None = None) -> Session:
    config = config or settings
    session = await db.get(Session, session_id)
    if session is None:
        raise AppError("Session not found", 404)
    if session.expires_at <= utcnow() or session.status == SessionStatus.EXPIRED:
        await purge_session(db, session_id, config)
        raise AppError("Session expired", 410)
    return session
