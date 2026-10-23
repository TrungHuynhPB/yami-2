"""Parse, claim, persist, and group a session. Routes and the worker call this, not SQL."""

from __future__ import annotations

import uuid
from datetime import timedelta
from pathlib import Path

import structlog
from sqlalchemy import delete, func, insert, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.status import (
    FAILURE_STATUSES,
    TERMINAL_STATUSES,
    AssignmentSource,
    RetrievalStatus,
    SessionStatus,
)
from app.core.time import utcnow
from app.db.models import Asset, Group, ManualDecision, Session
from app.services.grouping import (
    ClusterInput,
    DuplicateMember,
    cluster_assets,
    eligible_for_auto_group,
    plan_duplicate_groups,
)
from app.services.hashes import to_unsigned
from app.services.parsing import column_value, parse_table
from app.services.processor import ProcessOutcome
from app.services.storage import ensure_layout, session_root

log = structlog.get_logger()

DISK_LIMIT_ERROR = "Session disk limit reached"


def touch(session: Session, ttl_hours: int) -> None:
    now = utcnow()
    session.last_activity_at = now
    session.expires_at = now + timedelta(hours=ttl_hours)
    session.updated_at = now


async def status_counts(db: AsyncSession, session_id: uuid.UUID) -> dict[str, int]:
    rows = await db.execute(
        select(Asset.retrieval_status, func.count())
        .where(Asset.session_id == session_id)
        .group_by(Asset.retrieval_status)
    )
    return {status: int(count) for status, count in rows.all()}


async def refresh_progress(db: AsyncSession, session: Session) -> dict[str, int]:
    counts = await status_counts(db, session.id)
    session.asset_count = sum(counts.values())
    session.processed_count = sum(counts.get(status, 0) for status in TERMINAL_STATUSES)
    session.failed_count = sum(counts.get(status, 0) for status in FAILURE_STATUSES)
    session.updated_at = utcnow()
    return counts


def _next_group_number(names: list[str]) -> int:
    numbers: list[int] = []
    for name in names:
        if not name.startswith("Group "):
            continue
        suffix = name.removeprefix("Group ").strip()
        if suffix.isdigit():
            numbers.append(int(suffix))
    return max(numbers, default=0) + 1


def _group_name(brand: str, used_names: list[str]) -> str:
    if brand:
        prefix = f"{brand} · "
        taken = [int(name.removeprefix(prefix).strip()) for name in used_names if name.startswith(prefix) and name.removeprefix(prefix).strip().isdigit()]
        suffix = f" · {max(taken, default=0) + 1}"
        name = f"{brand[: 120 - len(suffix)]}{suffix}"
    else:
        name = f"Group {_next_group_number(used_names)}"
    used_names.append(name)
    return name[:120]


async def _clear_session_rows(db: AsyncSession, session_id: uuid.UUID) -> None:
    await db.execute(update(Group).where(Group.session_id == session_id).values(representative_asset_id=None))
    await db.execute(update(Asset).where(Asset.session_id == session_id).values(group_id=None))
    await db.execute(delete(ManualDecision).where(ManualDecision.session_id == session_id))
    await db.execute(delete(Asset).where(Asset.session_id == session_id))
    await db.execute(delete(Group).where(Group.session_id == session_id))


async def restore_review_groups(
    db: AsyncSession,
    session_id: uuid.UUID,
    named: list[tuple[uuid.UUID, str]],
) -> int:
    """Create one user group per saved name and attach those assets.

    Callers mark the assets manual before this runs. The group id is applied
    in one update per name so a large restored group does not need a row loop.
    """
    buckets: dict[str, list[uuid.UUID]] = {}
    for asset_id, name in named:
        cleaned = name.strip()[:120]
        if cleaned:
            buckets.setdefault(cleaned, []).append(asset_id)
    now = utcnow()
    for name, ids in buckets.items():
        group = Group(
            session_id=session_id,
            name=name,
            created_by="user",
            asset_count=len(ids),
            representative_asset_id=None,
            created_at=now,
            updated_at=now,
        )
        db.add(group)
        await db.flush()
        await db.execute(update(Asset).where(Asset.id.in_(ids)).values(group_id=group.id, updated_at=now))
        group.representative_asset_id = ids[0]
    return len(buckets)


async def parse_session(db: AsyncSession, session_id: uuid.UUID, settings: Settings) -> bool:
    session = await db.get(Session, session_id, with_for_update=True)
    if session is None or session.status not in {SessionStatus.CREATED, SessionStatus.PARSING}:
        return False
    session.status = SessionStatus.PARSING
    session.updated_at = utcnow()
    await db.commit()

    if not session.source_path:
        session.status = SessionStatus.FAILED
        session.error = "Upload is missing"
        session.updated_at = utcnow()
        await db.commit()
        return True

    try:
        parsed = parse_table(
            Path(session.source_path),
            max_assets=settings.max_assets,
            extra_hosts=settings.extra_adclarity_hosts,
            url_column=session.url_column,
            brand_column=session.brand_column,
        )
    except Exception as exc:
        log.exception("parse_failed", session_id=str(session_id))
        session = await db.get(Session, session_id)
        if session is not None:
            session.status = SessionStatus.FAILED
            session.error = str(exc) or "Could not read the upload"
            session.updated_at = utcnow()
            await db.commit()
        return True

    await _clear_session_rows(db, session_id)
    if not parsed.assets:
        session = await db.get(Session, session_id)
        if session is not None:
            session.status = SessionStatus.FAILED
            session.error = parsed.warning or "No URLs found"
            session.asset_count = 0
            session.updated_at = utcnow()
            await db.commit()
        return True

    now = utcnow()
    rows = [
        {
            "id": uuid.uuid4(),
            "session_id": session_id,
            "source_url": asset.source_url,
            "platform": asset.platform,
            "media_type": "unknown",
            "retrieval_status": asset.retrieval_status,
            "retrieval_error": asset.retrieval_error,
            "group_id": None,
            "assignment_source": asset.assignment_source,
            "irrelevant": asset.irrelevant,
            "faulty": asset.faulty,
            "row_index": asset.row_index,
            "source_columns": asset.source_columns,
            "created_at": now,
            "updated_at": now,
        }
        for asset in parsed.assets
    ]
    for start in range(0, len(rows), 1000):
        await db.execute(insert(Asset), rows[start : start + 1000])
    restored = await restore_review_groups(
        db,
        session_id,
        [(row["id"], asset.group_name) for row, asset in zip(rows, parsed.assets) if asset.group_name],
    )
    session = await db.get(Session, session_id)
    if session is None:
        return True
    session.grouped_count = restored
    session.status = SessionStatus.PROCESSING
    session.error = parsed.warning
    session.updated_at = utcnow()
    await refresh_progress(db, session)
    ensure_layout(session_root(settings.data_dir, session_id))
    await db.commit()
    log.info("session_parsed", session_id=str(session_id), assets=len(rows))
    return True


async def release_stale_locks(db: AsyncSession, session_id: uuid.UUID, *, older_than_seconds: int) -> None:
    cutoff = utcnow() - timedelta(seconds=older_than_seconds)
    await db.execute(
        update(Asset)
        .where(
            Asset.session_id == session_id,
            Asset.retrieval_status == RetrievalStatus.PROCESSING,
            Asset.locked_at.is_not(None),
            Asset.locked_at < cutoff,
        )
        .values(retrieval_status=RetrievalStatus.PENDING, locked_at=None, updated_at=utcnow())
    )


def representative_ids(rows: list[tuple[uuid.UUID, str, int]], limit: int) -> list[uuid.UUID]:
    """One pending row per URL, the lowest row index, up to limit URLs."""
    ordered = sorted(rows, key=lambda row: (row[2], str(row[0])))
    chosen: list[uuid.UUID] = []
    seen: set[str] = set()
    for asset_id, source_url, _row_index in ordered:
        if source_url in seen:
            continue
        seen.add(source_url)
        chosen.append(asset_id)
        if len(chosen) >= limit:
            break
    return chosen


async def claim_batch(db: AsyncSession, session_id: uuid.UUID, batch_size: int) -> list[Asset]:
    pending = (
        await db.execute(
            select(Asset.id, Asset.source_url, Asset.row_index)
            .where(
                Asset.session_id == session_id,
                Asset.retrieval_status == RetrievalStatus.PENDING,
                # Restored rows are manual before their thumbnail exists, so they must still be fetched.
            )
            .order_by(Asset.row_index)
        )
    ).all()
    chosen_ids = representative_ids([(row.id, row.source_url, row.row_index) for row in pending], batch_size)
    if not chosen_ids:
        return []
    assets = list(
        (
            await db.scalars(
                select(Asset)
                .where(
                    Asset.id.in_(chosen_ids),
                    Asset.retrieval_status == RetrievalStatus.PENDING,
                )
                .with_for_update(skip_locked=True)
            )
        ).all()
    )
    if not assets:
        return []
    now = utcnow()
    locked_ids = [asset.id for asset in assets]
    urls = [asset.source_url for asset in assets]
    for asset in assets:
        asset.retrieval_status = RetrievalStatus.PROCESSING
        asset.locked_at = now
        asset.updated_at = now
    await db.execute(
        update(Asset)
        .where(
            Asset.session_id == session_id,
            Asset.source_url.in_(urls),
            Asset.retrieval_status == RetrievalStatus.PENDING,
            Asset.id.not_in(locked_ids),
        )
        .values(retrieval_status=RetrievalStatus.PROCESSING, locked_at=now, updated_at=now)
    )
    await db.commit()
    return assets


async def remaining_work(db: AsyncSession, session_id: uuid.UUID) -> tuple[int, int]:
    rows = await status_counts(db, session_id)
    return rows.get(RetrievalStatus.PENDING, 0), rows.get(RetrievalStatus.PROCESSING, 0)


async def fail_pending(db: AsyncSession, session_id: uuid.UUID, message: str) -> None:
    await db.execute(
        update(Asset)
        .where(Asset.session_id == session_id, Asset.retrieval_status == RetrievalStatus.PENDING)
        .values(
            retrieval_status=RetrievalStatus.FAILED,
            retrieval_error=message,
            locked_at=None,
            updated_at=utcnow(),
        )
    )


def reused_outcome(asset_id: uuid.UUID, template: Asset) -> ProcessOutcome:
    """Copy a finished row onto a duplicate. No new download or hash."""
    return ProcessOutcome(
        asset_id=asset_id,
        status=template.retrieval_status,
        error=template.retrieval_error,
        media_type=template.media_type,
        phash=template.phash,
        dhash=template.dhash,
        thumbnail_path=template.local_thumbnail_path,
        ocr_text=template.ocr_text,
    )


async def finished_templates(db: AsyncSession, session_id: uuid.UUID, urls: list[str]) -> dict[str, Asset]:
    if not urls:
        return {}
    rows = (
        await db.scalars(
            select(Asset)
            .where(
                Asset.session_id == session_id,
                Asset.source_url.in_(urls),
                Asset.retrieval_status.in_(TERMINAL_STATUSES),
            )
            .order_by(Asset.row_index)
        )
    ).all()
    found: dict[str, Asset] = {}
    for asset in rows:
        current = found.get(asset.source_url)
        if current is None or (current.retrieval_status != RetrievalStatus.OK and asset.retrieval_status == RetrievalStatus.OK):
            found[asset.source_url] = asset
    return found


async def apply_outcomes(db: AsyncSession, outcomes: list[ProcessOutcome]) -> dict[uuid.UUID, tuple[int, int]]:
    """Save finished creatives. Returns newly completed rows and failures per session."""
    now = utcnow()
    deltas: dict[uuid.UUID, tuple[int, int]] = {}
    for outcome in outcomes:
        identity = (
            await db.execute(select(Asset.session_id, Asset.source_url).where(Asset.id == outcome.asset_id))
        ).one_or_none()
        if identity is None:
            continue
        session_id, source_url = identity
        result = await db.execute(
            update(Asset)
            .where(
                Asset.session_id == session_id,
                Asset.source_url == source_url,
                Asset.retrieval_status.notin_(TERMINAL_STATUSES),
            )
            .values(
                retrieval_status=outcome.status,
                retrieval_error=outcome.error,
                media_type=outcome.media_type,
                phash=outcome.phash,
                dhash=outcome.dhash,
                local_thumbnail_path=outcome.thumbnail_path,
                ocr_text=outcome.ocr_text,
                locked_at=None,
                updated_at=now,
            )
        )
        done = max(int(getattr(result, "rowcount", 0) or 0), 0)
        if done <= 0:
            continue
        failed = done if outcome.status in FAILURE_STATUSES else 0
        previous_done, previous_failed = deltas.get(session_id, (0, 0))
        deltas[session_id] = (previous_done + done, previous_failed + failed)
    return deltas


async def bump_progress(db: AsyncSession, session_id: uuid.UUID, *, done: int, failed: int) -> None:
    """Add finished rows to the session counters. No table scan."""
    if done <= 0 and failed <= 0:
        return
    await db.execute(
        update(Session)
        .where(Session.id == session_id)
        .values(
            processed_count=Session.processed_count + done,
            failed_count=Session.failed_count + failed,
            updated_at=utcnow(),
        )
    )


async def regroup_session(db: AsyncSession, session_id: uuid.UUID, settings: Settings) -> int:
    session = await db.get(Session, session_id)
    brand_column = session.brand_column if session is not None else None
    assets = list((await db.scalars(select(Asset).where(Asset.session_id == session_id))).all())
    manual_group_ids = {asset.group_id for asset in assets if asset.assignment_source == AssignmentSource.MANUAL and asset.group_id}
    now = utcnow()
    for asset in assets:
        if asset.assignment_source == AssignmentSource.MANUAL:
            continue
        asset.group_id = None
        asset.updated_at = now
        if asset.assignment_source == AssignmentSource.AUTO:
            asset.assignment_source = AssignmentSource.NONE
    await db.flush()

    groups = list((await db.scalars(select(Group).where(Group.session_id == session_id))).all())
    kept_names = [group.name for group in groups if group.id in manual_group_ids or group.created_by == "user"]
    for group in groups:
        if group.created_by == "auto" and group.id not in manual_group_ids:
            group.representative_asset_id = None
    await db.flush()
    for group in groups:
        if group.created_by == "auto" and group.id not in manual_group_ids:
            await db.delete(group)
    await db.flush()

    eligible: list[ClusterInput] = []
    by_id = {asset.id: asset for asset in assets}
    for asset in assets:
        if not eligible_for_auto_group(
            retrieval_status=asset.retrieval_status,
            irrelevant=asset.irrelevant,
            assignment_source=asset.assignment_source,
            phash=asset.phash,
            dhash=asset.dhash,
        ):
            continue
        assert asset.phash is not None and asset.dhash is not None
        eligible.append(
            ClusterInput(
                id=asset.id,
                phash=to_unsigned(asset.phash),
                dhash=to_unsigned(asset.dhash),
                row_index=asset.row_index,
                brand=column_value(asset.source_columns or {}, brand_column).casefold(),
            )
        )
    clusters = cluster_assets(
        eligible,
        phash_threshold=settings.phash_threshold,
        phash_loose_threshold=settings.phash_loose_threshold,
        dhash_threshold=settings.dhash_threshold,
    )
    used_names = list(kept_names)
    for member_ids in clusters:
        representative = member_ids[0]
        brand_label = column_value(by_id[representative].source_columns or {}, brand_column)
        group = Group(
            session_id=session_id,
            name=_group_name(brand_label, used_names),
            representative_asset_id=representative,
            created_by="auto",
            asset_count=len(member_ids),
            created_at=now,
            updated_at=now,
        )
        db.add(group)
        await db.flush()
        for member_id in member_ids:
            asset = by_id[member_id]
            asset.group_id = group.id
            asset.assignment_source = AssignmentSource.AUTO
            asset.updated_at = now
    members = [
        DuplicateMember(
            id=asset.id,
            source_url=asset.source_url,
            row_index=asset.row_index,
            retrieval_status=asset.retrieval_status,
            assignment_source=asset.assignment_source,
            irrelevant=asset.irrelevant,
            group_id=asset.group_id,
            has_hashes=asset.phash is not None and asset.dhash is not None,
        )
        for asset in assets
    ]
    join, create = plan_duplicate_groups(members)
    for asset_id, group_id in join.items():
        asset = by_id[asset_id]
        asset.group_id = group_id
        asset.assignment_source = AssignmentSource.AUTO
        asset.updated_at = now
    for member_ids in create:
        representative = member_ids[0]
        brand_label = column_value(by_id[representative].source_columns or {}, brand_column)
        group = Group(
            session_id=session_id,
            name=_group_name(brand_label, used_names),
            representative_asset_id=representative,
            created_by="auto",
            asset_count=len(member_ids),
            created_at=now,
            updated_at=now,
        )
        db.add(group)
        await db.flush()
        for member_id in member_ids:
            asset = by_id[member_id]
            asset.group_id = group.id
            asset.assignment_source = AssignmentSource.AUTO
            asset.updated_at = now
    await db.flush()
    kept_groups = list((await db.scalars(select(Group).where(Group.session_id == session_id))).all())
    for group in kept_groups:
        await refresh_group(db, group.id)
    await db.flush()
    total = await db.scalar(select(func.count()).select_from(Group).where(Group.session_id == session_id))
    session = await db.get(Session, session_id)
    if session is not None:
        session.grouped_count = int(total or 0)
        session.updated_at = utcnow()
    return int(total or 0)


async def refresh_group(db: AsyncSession, group_id: uuid.UUID | None) -> None:
    if group_id is None:
        return
    group = await db.get(Group, group_id)
    if group is None:
        return
    count = await db.scalar(select(func.count()).select_from(Asset).where(Asset.group_id == group_id))
    total = int(count or 0)
    if total == 0 and group.created_by == "auto":
        group.representative_asset_id = None
        await db.flush()
        await db.delete(group)
        return
    group.asset_count = total
    still_there = await db.scalar(
        select(Asset.id).where(Asset.id == group.representative_asset_id, Asset.group_id == group_id)
    )
    if still_there is None:
        replacement = await db.scalar(
            select(Asset.id).where(Asset.group_id == group_id, Asset.local_thumbnail_path.is_not(None)).order_by(Asset.row_index).limit(1)
        )
        if replacement is None:
            replacement = await db.scalar(select(Asset.id).where(Asset.group_id == group_id).order_by(Asset.row_index).limit(1))
        group.representative_asset_id = replacement
    group.updated_at = utcnow()


async def refresh_grouped_count(db: AsyncSession, session_id: uuid.UUID) -> None:
    total = await db.scalar(select(func.count()).select_from(Group).where(Group.session_id == session_id))
    session = await db.get(Session, session_id)
    if session is not None:
        session.grouped_count = int(total or 0)
        session.updated_at = utcnow()
