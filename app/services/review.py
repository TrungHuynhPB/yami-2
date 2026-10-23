"""Manual grouping decisions. These are stored apart from automatic assignment."""

from __future__ import annotations

import uuid

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import AppError
from app.core.status import AssignmentSource, SessionStatus
from app.core.time import utcnow
from app.db.models import Asset, Group, ManualDecision, Session
from app.services.parsing import assign_column
from app.services.pipeline import refresh_group, refresh_grouped_count, regroup_session, touch


async def _asset(db: AsyncSession, session_id: uuid.UUID, asset_id: uuid.UUID) -> Asset:
    asset = await db.get(Asset, asset_id)
    if asset is None or asset.session_id != session_id:
        raise AppError("Asset not found", 404)
    return asset


async def _record(
    db: AsyncSession,
    *,
    session_id: uuid.UUID,
    asset_id: uuid.UUID,
    action: str,
    from_group_id: uuid.UUID | None,
    to_group_id: uuid.UUID | None,
) -> None:
    db.add(
        ManualDecision(
            session_id=session_id,
            asset_id=asset_id,
            action=action,
            from_group_id=from_group_id,
            to_group_id=to_group_id,
        )
    )


async def remove_from_group(db: AsyncSession, session: Session, asset_id: uuid.UUID, settings: Settings) -> Asset:
    asset = await _asset(db, session.id, asset_id)
    previous = asset.group_id
    asset.group_id = None
    asset.assignment_source = AssignmentSource.MANUAL
    asset.updated_at = utcnow()
    await _record(db, session_id=session.id, asset_id=asset.id, action="remove", from_group_id=previous, to_group_id=None)
    await db.flush()
    await refresh_group(db, previous)
    await refresh_grouped_count(db, session.id)
    touch(session, settings.session_ttl_hours)
    await db.commit()
    await db.refresh(asset)
    return asset


async def move_asset(
    db: AsyncSession,
    session: Session,
    asset_id: uuid.UUID,
    settings: Settings,
    *,
    group_id: uuid.UUID | None,
    new_group_name: str | None,
) -> Asset:
    if (group_id is None) == (not new_group_name):
        raise AppError("Choose an existing group or a new group name", 400)
    asset = await _asset(db, session.id, asset_id)
    previous = asset.group_id
    if new_group_name:
        name = new_group_name.strip()
        if not name:
            raise AppError("Group name is required", 400)
        group = Group(
            session_id=session.id,
            name=name[:120],
            created_by="user",
            asset_count=0,
            created_at=utcnow(),
            updated_at=utcnow(),
        )
        db.add(group)
        await db.flush()
    else:
        group = await db.get(Group, group_id)
        if group is None or group.session_id != session.id:
            raise AppError("Group not found", 404)
    asset.group_id = group.id
    asset.assignment_source = AssignmentSource.MANUAL
    asset.irrelevant = False
    asset.updated_at = utcnow()
    if group.representative_asset_id is None and asset.local_thumbnail_path:
        group.representative_asset_id = asset.id
    await _record(
        db,
        session_id=session.id,
        asset_id=asset.id,
        action="move",
        from_group_id=previous,
        to_group_id=group.id,
    )
    await db.flush()
    if previous != group.id:
        await refresh_group(db, previous)
    await refresh_group(db, group.id)
    await refresh_grouped_count(db, session.id)
    touch(session, settings.session_ttl_hours)
    await db.commit()
    await db.refresh(asset)
    return asset


async def apply_moves(
    db: AsyncSession,
    session: Session,
    settings: Settings,
    moves: list[tuple[uuid.UUID, uuid.UUID | None, str | None]],
) -> int:
    """Apply drag-and-drop edits in one commit. Each item is asset, group, or a new brand."""
    touched: set[uuid.UUID | None] = set()
    for asset_id, group_id, brand in moves:
        asset = await _asset(db, session.id, asset_id)
        previous = asset.group_id
        if brand is not None:
            cleaned = brand.strip()
            if not cleaned:
                raise AppError("Brand name is required", 400)
            if not session.brand_column:
                raise AppError("This session has no brand column", 400)
            asset.source_columns = assign_column(dict(asset.source_columns or {}), session.brand_column, cleaned)
            asset.assignment_source = AssignmentSource.MANUAL
            asset.irrelevant = False
            asset.updated_at = utcnow()
            if group_id is not None:
                group = await db.get(Group, group_id)
                if group is None or group.session_id != session.id:
                    raise AppError("Group not found", 404)
                asset.group_id = group.id
                if group.representative_asset_id is None and asset.local_thumbnail_path:
                    group.representative_asset_id = asset.id
                await _record(
                    db,
                    session_id=session.id,
                    asset_id=asset.id,
                    action="brand",
                    from_group_id=previous,
                    to_group_id=group.id,
                )
                if previous != group.id:
                    touched.add(previous)
                touched.add(group.id)
            else:
                asset.group_id = None
                await _record(
                    db,
                    session_id=session.id,
                    asset_id=asset.id,
                    action="brand",
                    from_group_id=previous,
                    to_group_id=None,
                )
                touched.add(previous)
            continue
        if group_id is None:
            asset.group_id = None
            asset.assignment_source = AssignmentSource.MANUAL
            asset.updated_at = utcnow()
            await _record(
                db,
                session_id=session.id,
                asset_id=asset.id,
                action="remove",
                from_group_id=previous,
                to_group_id=None,
            )
            touched.add(previous)
            continue
        group = await db.get(Group, group_id)
        if group is None or group.session_id != session.id:
            raise AppError("Group not found", 404)
        asset.group_id = group.id
        asset.assignment_source = AssignmentSource.MANUAL
        asset.irrelevant = False
        asset.updated_at = utcnow()
        if group.representative_asset_id is None and asset.local_thumbnail_path:
            group.representative_asset_id = asset.id
        await _record(
            db,
            session_id=session.id,
            asset_id=asset.id,
            action="move",
            from_group_id=previous,
            to_group_id=group.id,
        )
        if previous != group.id:
            touched.add(previous)
        touched.add(group.id)
    await db.flush()
    for group_id in touched:
        await refresh_group(db, group_id)
    await refresh_grouped_count(db, session.id)
    touch(session, settings.session_ttl_hours)
    await db.commit()
    return len(moves)


async def set_faulty(db: AsyncSession, session: Session, asset_id: uuid.UUID, settings: Settings, *, faulty: bool) -> Asset:
    """Flag a creative without taking it out of its group."""
    asset = await _asset(db, session.id, asset_id)
    asset.faulty = faulty
    asset.updated_at = utcnow()
    await _record(
        db,
        session_id=session.id,
        asset_id=asset.id,
        action="faulty" if faulty else "clear_faulty",
        from_group_id=asset.group_id,
        to_group_id=asset.group_id,
    )
    touch(session, settings.session_ttl_hours)
    await db.commit()
    await db.refresh(asset)
    return asset


async def mark_irrelevant(db: AsyncSession, session: Session, asset_id: uuid.UUID, settings: Settings) -> Asset:
    asset = await _asset(db, session.id, asset_id)
    previous = asset.group_id
    asset.group_id = None
    asset.irrelevant = True
    asset.assignment_source = AssignmentSource.MANUAL
    asset.updated_at = utcnow()
    await _record(
        db,
        session_id=session.id,
        asset_id=asset.id,
        action="irrelevant",
        from_group_id=previous,
        to_group_id=None,
    )
    await db.flush()
    await refresh_group(db, previous)
    await refresh_grouped_count(db, session.id)
    touch(session, settings.session_ttl_hours)
    await db.commit()
    await db.refresh(asset)
    return asset


async def restore_asset(db: AsyncSession, session: Session, asset_id: uuid.UUID, settings: Settings) -> Asset:
    asset = await _asset(db, session.id, asset_id)
    asset.irrelevant = False
    asset.assignment_source = AssignmentSource.MANUAL
    asset.updated_at = utcnow()
    await _record(
        db,
        session_id=session.id,
        asset_id=asset.id,
        action="restore",
        from_group_id=None,
        to_group_id=asset.group_id,
    )
    touch(session, settings.session_ttl_hours)
    await db.commit()
    await db.refresh(asset)
    return asset


async def merge_groups(
    db: AsyncSession,
    session: Session,
    settings: Settings,
    *,
    source_id: uuid.UUID,
    target_id: uuid.UUID,
) -> int:
    """Move every asset from one group into another with a single update."""
    if source_id == target_id:
        raise AppError("Choose a different group", 400)
    source = await db.get(Group, source_id)
    target = await db.get(Group, target_id)
    if source is None or source.session_id != session.id or target is None or target.session_id != session.id:
        raise AppError("Group not found", 404)
    now = utcnow()
    result = await db.execute(
        update(Asset)
        .where(Asset.session_id == session.id, Asset.group_id == source.id)
        .values(
            group_id=target.id,
            assignment_source=AssignmentSource.MANUAL,
            irrelevant=False,
            updated_at=now,
        )
    )
    moved = int(getattr(result, "rowcount", 0) or 0)
    if target.representative_asset_id is None:
        cover = await db.scalar(
            select(Asset.id)
            .where(Asset.group_id == target.id, Asset.local_thumbnail_path.is_not(None))
            .order_by(Asset.row_index)
            .limit(1)
        )
        if cover is None:
            cover = await db.scalar(select(Asset.id).where(Asset.group_id == target.id).order_by(Asset.row_index).limit(1))
        target.representative_asset_id = cover
    source.representative_asset_id = None
    await db.flush()
    await db.delete(source)
    await db.flush()
    await refresh_group(db, target.id)
    await refresh_grouped_count(db, session.id)
    touch(session, settings.session_ttl_hours)
    await db.commit()
    return moved


async def rename_group(db: AsyncSession, session: Session, group_id: uuid.UUID, name: str, settings: Settings) -> Group:
    group = await db.get(Group, group_id)
    if group is None or group.session_id != session.id:
        raise AppError("Group not found", 404)
    cleaned = name.strip()
    if not cleaned:
        raise AppError("Group name is required", 400)
    group.name = cleaned[:120]
    group.updated_at = utcnow()
    touch(session, settings.session_ttl_hours)
    await db.commit()
    await db.refresh(group)
    return group


async def create_group(db: AsyncSession, session: Session, name: str, settings: Settings) -> Group:
    cleaned = name.strip()
    if not cleaned:
        raise AppError("Group name is required", 400)
    group = Group(
        session_id=session.id,
        name=cleaned[:120],
        created_by="user",
        asset_count=0,
        created_at=utcnow(),
        updated_at=utcnow(),
    )
    db.add(group)
    await db.flush()
    await refresh_grouped_count(db, session.id)
    touch(session, settings.session_ttl_hours)
    await db.commit()
    await db.refresh(group)
    return group


async def regroup(db: AsyncSession, session: Session, settings: Settings) -> Session:
    if session.status != SessionStatus.READY:
        raise AppError("Grouping can run again once processing has finished", 409)
    session.status = SessionStatus.GROUPING
    session.updated_at = utcnow()
    await db.commit()
    await regroup_session(db, session.id, settings)
    updated = await db.get(Session, session.id)
    if updated is None:
        raise AppError("Session not found", 404)
    updated.status = SessionStatus.READY
    touch(updated, settings.session_ttl_hours)
    await db.commit()
    await db.refresh(updated)
    return updated


async def group_name_map(db: AsyncSession, session_id: uuid.UUID) -> dict[uuid.UUID, str]:
    rows = await db.scalars(select(Group).where(Group.session_id == session_id))
    return {group.id: group.name for group in rows}
