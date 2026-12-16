"""Read models for the review UI."""

from __future__ import annotations

import uuid

from sqlalchemy import or_, select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.core.status import FAILURE_STATUSES, RetrievalStatus
from app.db.models import Asset, Group, Session
from app.schemas import (
    AssetCard,
    AssetDetail,
    AssetPage,
    BrandBox,
    BrandChip,
    FeedItem,
    FeedPage,
    GroupCard,
    GroupPage,
    SessionSummary,
    StackCard,
)
from app.services.exporting import export_row
from app.services.parsing import column_value


def thumbnail_url(session_id: uuid.UUID, asset: Asset | None) -> str | None:
    if asset is None or asset.retrieval_status != RetrievalStatus.OK or not asset.local_thumbnail_path:
        return None
    return f"/api/sessions/{session_id}/assets/{asset.id}/thumbnail"


def asset_card(asset: Asset, group_names: dict[uuid.UUID, str], *, brand: str = "") -> AssetCard:
    return AssetCard(
        id=asset.id,
        source_url=asset.source_url,
        platform=asset.platform,
        media_type=asset.media_type,
        retrieval_status=asset.retrieval_status,
        retrieval_error=asset.retrieval_error,
        group_id=asset.group_id,
        group_name=group_names.get(asset.group_id) if asset.group_id else None,
        assignment_source=asset.assignment_source,
        irrelevant=asset.irrelevant,
        faulty=asset.faulty,
        row_index=asset.row_index,
        ocr_text=asset.ocr_text,
        thumbnail_url=thumbnail_url(asset.session_id, asset),
        brand=brand,
    )


def asset_detail(asset: Asset) -> AssetDetail:
    return AssetDetail(
        id=asset.id,
        source_url=asset.source_url,
        thumbnail_url=thumbnail_url(asset.session_id, asset),
        row_index=asset.row_index,
        faulty=asset.faulty,
        source_columns=dict(asset.source_columns or {}),
    )


def group_card(group: Group, representative: Asset | None) -> GroupCard:
    return GroupCard(
        id=group.id,
        name=group.name,
        asset_count=group.asset_count,
        representative_asset_id=group.representative_asset_id,
        thumbnail_url=thumbnail_url(group.session_id, representative),
        created_by=group.created_by,
    )


async def export_rows(db: AsyncSession, session_id: uuid.UUID) -> list[dict[str, object]]:
    assets = list(
        (await db.scalars(select(Asset).where(Asset.session_id == session_id).order_by(Asset.row_index, Asset.id))).all()
    )
    group_ids = {asset.group_id for asset in assets if asset.group_id}
    names: dict[uuid.UUID, str] = {}
    if group_ids:
        groups = await db.scalars(select(Group).where(Group.id.in_(group_ids)))
        names = {group.id: group.name for group in groups}
    return [
        export_row(
            row_index=asset.row_index,
            source_url=asset.source_url,
            platform=asset.platform,
            media_type=asset.media_type,
            retrieval_status=asset.retrieval_status,
            retrieval_error=asset.retrieval_error,
            group_id=str(asset.group_id) if asset.group_id else None,
            group_name=names.get(asset.group_id) if asset.group_id else None,
            irrelevant=asset.irrelevant,
            faulty=asset.faulty,
            assignment_source=asset.assignment_source,
            phash=asset.phash,
            dhash=asset.dhash,
            ocr_text=asset.ocr_text,
            source_columns=asset.source_columns,
        )
        for asset in assets
    ]


async def summary_for(_db: AsyncSession, session: Session) -> SessionSummary:
    done = session.processed_count
    failed = session.failed_count
    remaining = max(0, session.asset_count - done)
    return SessionSummary(
        id=session.id,
        status=session.status,
        filename=session.filename,
        asset_count=session.asset_count,
        processed_count=done,
        failed_count=failed,
        grouped_count=session.grouped_count,
        pending_count=remaining,
        processing_count=0,
        ok_count=max(0, done - failed),
        error=session.error,
        expires_at=session.expires_at,
        counts_by_status={},
        url_column=session.url_column,
        brand_column=session.brand_column,
    )


async def _representatives(db: AsyncSession, groups: list[Group]) -> dict[uuid.UUID, Asset]:
    ids = [group.representative_asset_id for group in groups if group.representative_asset_id]
    if not ids:
        return {}
    rows = await db.scalars(select(Asset).where(Asset.id.in_(ids)))
    return {asset.id: asset for asset in rows}


def _decode_asset_cursor(cursor: str) -> tuple[int, uuid.UUID]:
    try:
        _prefix, row_text, asset_text = cursor.split(":", 2)
        return int(row_text), uuid.UUID(asset_text)
    except (ValueError, AttributeError) as exc:
        raise AppError("Invalid cursor", 400) from exc


async def list_groups(db: AsyncSession, session_id: uuid.UUID, *, cursor: str | None, limit: int) -> GroupPage:
    offset = 0
    if cursor:
        if not cursor.startswith("g:"):
            raise AppError("Invalid cursor", 400)
        try:
            offset = int(cursor[2:])
        except ValueError as exc:
            raise AppError("Invalid cursor", 400) from exc
    rows = list(
        (
            await db.scalars(
                select(Group)
                .where(Group.session_id == session_id)
                .order_by(Group.asset_count.desc(), Group.created_at.asc())
                .offset(offset)
                .limit(limit + 1)
            )
        ).all()
    )
    next_cursor = None
    if len(rows) > limit:
        rows = rows[:limit]
        next_cursor = f"g:{offset + limit}"
    reps = await _representatives(db, rows)
    return GroupPage(
        items=[
            group_card(group, reps.get(group.representative_asset_id) if group.representative_asset_id else None)
            for group in rows
        ],
        next_cursor=next_cursor,
    )


async def list_assets(
    db: AsyncSession,
    session_id: uuid.UUID,
    *,
    tab: str | None,
    group_id: uuid.UUID | None,
    cursor: str | None,
    limit: int,
) -> AssetPage:
    stmt = select(Asset).where(Asset.session_id == session_id)
    if group_id is not None:
        stmt = stmt.where(Asset.group_id == group_id)
    elif tab == "ungrouped":
        stmt = stmt.where(Asset.group_id.is_(None), Asset.retrieval_status == RetrievalStatus.OK)
    elif tab == "failed":
        stmt = stmt.where(Asset.retrieval_status.in_(FAILURE_STATUSES))
    elif tab in {None, "all"}:
        stmt = stmt.where(
            (Asset.retrieval_status == RetrievalStatus.OK) | (Asset.retrieval_status.in_(FAILURE_STATUSES))
        )
    else:
        raise AppError("Unknown asset filter", 400)
    if cursor:
        row_index, asset_id = _decode_asset_cursor(cursor)
        stmt = stmt.where(tuple_(Asset.row_index, Asset.id) > tuple_(row_index, asset_id))
    rows = list((await db.scalars(stmt.order_by(Asset.row_index, Asset.id).limit(limit + 1))).all())
    next_cursor = None
    if len(rows) > limit:
        rows = rows[:limit]
        last = rows[-1]
        next_cursor = f"a:{last.row_index}:{last.id}"
    group_ids = {asset.group_id for asset in rows if asset.group_id}
    names: dict[uuid.UUID, str] = {}
    if group_ids:
        groups = await db.scalars(select(Group).where(Group.id.in_(group_ids)))
        names = {group.id: group.name for group in groups}
    return AssetPage(items=[asset_card(asset, names) for asset in rows], next_cursor=next_cursor)


async def feed(
    db: AsyncSession,
    session_id: uuid.UUID,
    *,
    tab: str,
    cursor: str | None,
    limit: int,
) -> FeedPage:
    if tab == "groups":
        page = await list_groups(db, session_id, cursor=cursor, limit=limit)
        return FeedPage(
            items=[FeedItem(kind="group", group=item) for item in page.items],
            next_cursor=page.next_cursor,
        )
    if tab in {"ungrouped", "failed"}:
        page = await list_assets(db, session_id, tab=tab, group_id=None, cursor=cursor, limit=limit)
        return FeedPage(
            items=[FeedItem(kind="asset", asset=item) for item in page.items],
            next_cursor=page.next_cursor,
        )
    if tab != "all":
        raise AppError("Unknown tab", 400)

    phase = "g"
    payload: str | None = None
    if cursor and cursor.startswith("u:"):
        phase = "u"
        payload = cursor[2:] or None
    elif cursor and cursor.startswith("f:"):
        phase = "f"
        payload = cursor[2:] or None
    elif cursor and cursor.startswith("g:"):
        phase = "g"
        payload = cursor
    elif cursor:
        raise AppError("Invalid cursor", 400)

    items: list[FeedItem] = []
    if phase == "g":
        group_page = await list_groups(db, session_id, cursor=payload, limit=limit)
        items.extend(FeedItem(kind="group", group=item) for item in group_page.items)
        if group_page.next_cursor:
            return FeedPage(items=items, next_cursor=group_page.next_cursor)
        phase = "u"
        payload = None
    if phase == "u" and len(items) < limit:
        asset_page = await list_assets(
            db, session_id, tab="ungrouped", group_id=None, cursor=payload, limit=limit - len(items)
        )
        items.extend(FeedItem(kind="asset", asset=item) for item in asset_page.items)
        if asset_page.next_cursor:
            return FeedPage(items=items, next_cursor=f"u:{asset_page.next_cursor}")
        phase = "f"
        payload = None
    if phase == "f" and len(items) < limit:
        asset_page = await list_assets(
            db, session_id, tab="failed", group_id=None, cursor=payload, limit=limit - len(items)
        )
        items.extend(FeedItem(kind="asset", asset=item) for item in asset_page.items)
        if asset_page.next_cursor:
            return FeedPage(items=items, next_cursor=f"f:{asset_page.next_cursor}")
    return FeedPage(items=items, next_cursor=None)


def brand_name(source_columns: dict[str, str] | None, brand_column: str | None) -> str:
    if not brand_column:
        return "All"
    label = column_value(source_columns or {}, brand_column)
    return label or "No brand"


async def brand_box(db: AsyncSession, session: Session, brand: str | None) -> BrandBox:
    """One brand page: pHash stacks for that brand, plus images that are not in a group."""
    assets = list(
        (
            await db.scalars(
                select(Asset)
                .where(
                    Asset.session_id == session.id,
                    Asset.irrelevant.is_(False),
                    or_(Asset.retrieval_status == RetrievalStatus.OK, Asset.platform == "tiktok"),
                )
                .order_by(Asset.row_index, Asset.id)
            )
        ).all()
    )
    groups = list((await db.scalars(select(Group).where(Group.session_id == session.id))).all())
    group_by_id = {group.id: group for group in groups}
    names = {group.id: group.name for group in groups}

    counts: dict[str, int] = {}
    grouped: dict[str, set[uuid.UUID]] = {}
    for asset in assets:
        label = brand_name(asset.source_columns, session.brand_column)
        counts[label] = counts.get(label, 0) + 1
        if asset.group_id and asset.group_id in group_by_id:
            grouped.setdefault(label, set()).add(asset.group_id)
    chips = [
        BrandChip(name=label, asset_count=counts[label], group_count=len(grouped.get(label, set())))
        for label in sorted(counts, key=str.casefold)
    ]
    if not chips:
        chips = [BrandChip(name="All" if not session.brand_column else "No brand", asset_count=0, group_count=0)]
    selected = brand if brand and any(chip.name == brand for chip in chips) else chips[0].name

    members: dict[uuid.UUID, list[AssetCard]] = {}
    loose: list[AssetCard] = []
    for asset in assets:
        if brand_name(asset.source_columns, session.brand_column) != selected:
            continue
        card = asset_card(asset, names, brand=selected)
        if asset.group_id and asset.group_id in group_by_id:
            members.setdefault(asset.group_id, []).append(card)
        else:
            loose.append(card)

    stacks: list[StackCard] = []
    for group_id, cards in members.items():
        group = group_by_id[group_id]
        representative_id = group.representative_asset_id
        if representative_id not in {card.id for card in cards}:
            representative_id = cards[0].id
        cover = next(card for card in cards if card.id == representative_id)
        ordered = [cover, *[card for card in cards if card.id != cover.id]]
        stacks.append(
            StackCard(
                id=group.id,
                name=group.name,
                asset_count=len(ordered),
                representative_asset_id=cover.id,
                thumbnail_url=cover.thumbnail_url,
                created_by=group.created_by,
                members=ordered,
            )
        )
    stacks.sort(key=lambda stack: (-stack.asset_count, stack.name.casefold()))
    return BrandBox(brand=selected, brands=chips, stacks=stacks, loose=loose)
