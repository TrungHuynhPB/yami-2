"""HTTP routes. Handlers validate input and delegate to services."""

from __future__ import annotations

import asyncio
import json
import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile
from fastapi.responses import FileResponse, Response, StreamingResponse
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_redis, load_active_session
from app.core.config import settings
from app.core.errors import AppError
from app.core.status import SessionStatus
from app.db.models import Asset
from app.db.session import SessionLocal, get_db
from app.schemas import (
    AssetCard,
    AssetDetail,
    AssetPage,
    FaultyRequest,
    FeedPage,
    GroupCard,
    GroupPage,
    HeaderPreview,
    BrandBox,
    MergeRequest,
    MergeResult,
    MoveBatchRequest,
    MoveBatchResult,
    MoveRequest,
    NameRequest,
    SessionSummary,
)
from app.services.cleanup import purge_session
from app.services.exporting import rows_to_json, rows_to_xlsx
from app.services.pipeline import touch
from app.services.review import (
    apply_moves,
    create_group,
    group_name_map,
    mark_irrelevant,
    merge_groups,
    set_faulty,
    move_asset,
    regroup,
    remove_from_group,
    rename_group,
    restore_asset,
)
from app.services.storage import session_root
from app.services.uploads import create_from_upload, inspect_upload
from app.services.views import asset_card, asset_detail, brand_box, export_rows, feed, group_card, list_assets, list_groups, summary_for

router = APIRouter(prefix="/api")


@router.get("/health")
async def health(db: AsyncSession = Depends(get_db), redis: Redis = Depends(get_redis)) -> dict[str, str]:
    try:
        await db.execute(select(1))
        await redis.ping()
    except Exception as exc:
        raise AppError("Unhealthy", 503) from exc
    return {"status": "ok"}


@router.post("/spreadsheet-headers", response_model=HeaderPreview)
async def spreadsheet_headers(file: UploadFile = File(...)) -> HeaderPreview:
    data = await file.read(settings.max_upload_bytes + 1)
    preview = inspect_upload(filename=file.filename or "upload.csv", data=data, settings=settings)
    return HeaderPreview(
        headers=preview.headers,
        url_column=preview.url_column,
        brand_column=preview.brand_column,
        resumes=preview.resumes,
    )


@router.post("/sessions", status_code=201, response_model=SessionSummary)
async def create_session(
    file: UploadFile = File(...),
    url_column: str | None = Form(default=None),
    brand_column: str | None = Form(default=None),
    db: AsyncSession = Depends(get_db),
    redis: Redis = Depends(get_redis),
) -> SessionSummary:
    data = await file.read(settings.max_upload_bytes + 1)
    session = await create_from_upload(
        db,
        redis,
        filename=file.filename or "upload.csv",
        data=data,
        settings=settings,
        url_column=url_column,
        brand_column=brand_column,
    )
    return await summary_for(db, session)


@router.get("/sessions/{session_id}", response_model=SessionSummary)
async def get_session(session_id: uuid.UUID, db: AsyncSession = Depends(get_db)) -> SessionSummary:
    session = await load_active_session(db, session_id)
    touch(session, settings.session_ttl_hours)
    await db.commit()
    return await summary_for(db, session)


@router.get("/sessions/{session_id}/events")
async def session_events(session_id: uuid.UUID) -> StreamingResponse:
    async def stream():
        from app.db.models import Session

        first = True
        while True:
            async with SessionLocal() as db:
                session = await db.get(Session, session_id)
                if session is None:
                    payload = {"error": "Session not found"}
                    yield f"retry: 86400000\ndata: {json.dumps(payload)}\n\n"
                    return
                if first:
                    touch(session, settings.session_ttl_hours)
                    await db.commit()
                    first = False
                summary = await summary_for(db, session)
                status = summary.status
            terminal = status in {SessionStatus.READY, SessionStatus.FAILED, SessionStatus.EXPIRED}
            prefix = "retry: 86400000\n" if terminal else ""
            yield f"{prefix}data: {summary.model_dump_json()}\n\n"
            if terminal:
                return
            await asyncio.sleep(1)

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("/sessions/{session_id}/feed", response_model=FeedPage)
async def session_feed(
    session_id: uuid.UUID,
    tab: str = Query(default="all"),
    cursor: str | None = None,
    limit: int = Query(default=60, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
) -> FeedPage:
    await load_active_session(db, session_id)
    return await feed(db, session_id, tab=tab, cursor=cursor, limit=limit)


@router.get("/sessions/{session_id}/brand-box", response_model=BrandBox)
async def session_brand_box(
    session_id: uuid.UUID,
    brand: str | None = None,
    db: AsyncSession = Depends(get_db),
) -> BrandBox:
    session = await load_active_session(db, session_id)
    return await brand_box(db, session, brand)


@router.post("/sessions/{session_id}/moves", response_model=MoveBatchResult)
async def post_moves(
    session_id: uuid.UUID,
    body: MoveBatchRequest,
    db: AsyncSession = Depends(get_db),
) -> MoveBatchResult:
    session = await load_active_session(db, session_id)
    applied = await apply_moves(
        db,
        session,
        settings,
        [(item.asset_id, item.group_id, item.brand) for item in body.moves],
    )
    return MoveBatchResult(applied=applied)


@router.get("/sessions/{session_id}/groups", response_model=GroupPage)
async def session_groups(
    session_id: uuid.UUID,
    cursor: str | None = None,
    limit: int = Query(default=60, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
) -> GroupPage:
    await load_active_session(db, session_id)
    return await list_groups(db, session_id, cursor=cursor, limit=limit)


@router.get("/sessions/{session_id}/assets", response_model=AssetPage)
async def session_assets(
    session_id: uuid.UUID,
    tab: str | None = None,
    group_id: uuid.UUID | None = None,
    cursor: str | None = None,
    limit: int = Query(default=60, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
) -> AssetPage:
    await load_active_session(db, session_id)
    return await list_assets(db, session_id, tab=tab, group_id=group_id, cursor=cursor, limit=limit)


@router.get("/sessions/{session_id}/assets/{asset_id}", response_model=AssetDetail)
async def get_asset(session_id: uuid.UUID, asset_id: uuid.UUID, db: AsyncSession = Depends(get_db)) -> AssetDetail:
    await load_active_session(db, session_id)
    asset = await db.get(Asset, asset_id)
    if asset is None or asset.session_id != session_id:
        raise AppError("Asset not found", 404)
    return asset_detail(asset)


@router.post("/sessions/{session_id}/assets/{asset_id}/faulty", response_model=AssetCard)
async def post_faulty(
    session_id: uuid.UUID,
    asset_id: uuid.UUID,
    body: FaultyRequest,
    db: AsyncSession = Depends(get_db),
) -> AssetCard:
    session = await load_active_session(db, session_id)
    asset = await set_faulty(db, session, asset_id, settings, faulty=body.faulty)
    names = await group_name_map(db, session_id)
    return asset_card(asset, names)


@router.get("/sessions/{session_id}/assets/{asset_id}/thumbnail")
async def asset_thumbnail(session_id: uuid.UUID, asset_id: uuid.UUID, db: AsyncSession = Depends(get_db)) -> FileResponse:
    await load_active_session(db, session_id)
    asset = await db.get(Asset, asset_id)
    if asset is None or asset.session_id != session_id or not asset.local_thumbnail_path:
        raise AppError("Thumbnail not found", 404)
    path = Path(asset.local_thumbnail_path).resolve()
    root = (session_root(settings.data_dir, session_id) / "thumbnails").resolve()
    if not path.is_relative_to(root) or not path.is_file():
        raise AppError("Thumbnail not found", 404)
    return FileResponse(path, media_type="image/webp", headers={"Cache-Control": "no-store"})


@router.post("/sessions/{session_id}/groups", response_model=GroupCard)
async def post_group(
    session_id: uuid.UUID,
    body: NameRequest,
    db: AsyncSession = Depends(get_db),
) -> GroupCard:
    session = await load_active_session(db, session_id)
    group = await create_group(db, session, body.name, settings)
    return group_card(group, None)


@router.post("/sessions/{session_id}/groups/{group_id}/merge", response_model=MergeResult)
async def post_merge_group(
    session_id: uuid.UUID,
    group_id: uuid.UUID,
    body: MergeRequest,
    db: AsyncSession = Depends(get_db),
) -> MergeResult:
    session = await load_active_session(db, session_id)
    merged = await merge_groups(db, session, settings, source_id=group_id, target_id=body.target_group_id)
    return MergeResult(merged=merged)


@router.patch("/sessions/{session_id}/groups/{group_id}", response_model=GroupCard)
async def patch_group(
    session_id: uuid.UUID,
    group_id: uuid.UUID,
    body: NameRequest,
    db: AsyncSession = Depends(get_db),
) -> GroupCard:
    session = await load_active_session(db, session_id)
    group = await rename_group(db, session, group_id, body.name, settings)
    representative = await db.get(Asset, group.representative_asset_id) if group.representative_asset_id else None
    return group_card(group, representative)


@router.post("/sessions/{session_id}/assets/{asset_id}/remove", response_model=AssetCard)
async def post_remove(
    session_id: uuid.UUID,
    asset_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
) -> AssetCard:
    session = await load_active_session(db, session_id)
    asset = await remove_from_group(db, session, asset_id, settings)
    names = await group_name_map(db, session_id)
    return asset_card(asset, names)


@router.post("/sessions/{session_id}/assets/{asset_id}/move", response_model=AssetCard)
async def post_move(
    session_id: uuid.UUID,
    asset_id: uuid.UUID,
    body: MoveRequest,
    db: AsyncSession = Depends(get_db),
) -> AssetCard:
    session = await load_active_session(db, session_id)
    asset = await move_asset(
        db,
        session,
        asset_id,
        settings,
        group_id=body.group_id,
        new_group_name=body.new_group_name,
    )
    names = await group_name_map(db, session_id)
    return asset_card(asset, names)


@router.post("/sessions/{session_id}/assets/{asset_id}/irrelevant", response_model=AssetCard)
async def post_irrelevant(
    session_id: uuid.UUID,
    asset_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
) -> AssetCard:
    session = await load_active_session(db, session_id)
    asset = await mark_irrelevant(db, session, asset_id, settings)
    names = await group_name_map(db, session_id)
    return asset_card(asset, names)


@router.post("/sessions/{session_id}/assets/{asset_id}/restore", response_model=AssetCard)
async def post_restore(
    session_id: uuid.UUID,
    asset_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
) -> AssetCard:
    session = await load_active_session(db, session_id)
    asset = await restore_asset(db, session, asset_id, settings)
    names = await group_name_map(db, session_id)
    return asset_card(asset, names)


@router.post("/sessions/{session_id}/regroup", response_model=SessionSummary)
async def post_regroup(session_id: uuid.UUID, db: AsyncSession = Depends(get_db)) -> SessionSummary:
    session = await load_active_session(db, session_id)
    session = await regroup(db, session, settings)
    return await summary_for(db, session)


@router.post("/sessions/{session_id}/export")
async def post_export(
    session_id: uuid.UUID,
    format: str = Query(default="xlsx", pattern="^(xlsx|json)$"),
    db: AsyncSession = Depends(get_db),
) -> Response:
    session = await load_active_session(db, session_id)
    if session.asset_count <= 0:
        raise AppError("Nothing to export yet", 409)
    rows = await export_rows(db, session_id)
    if format == "json":
        payload = rows_to_json(rows)
        media_type = "application/json"
        filename = f"review-{session_id}.json"
    else:
        payload = rows_to_xlsx(rows)
        media_type = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        filename = f"review-{session_id}.xlsx"
    export_path = session_root(settings.data_dir, session_id) / "exports" / filename
    export_path.parent.mkdir(parents=True, exist_ok=True)
    export_path.write_bytes(payload)
    touch(session, settings.session_ttl_hours)
    await db.commit()
    return Response(
        content=payload,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.post("/sessions/{session_id}/finish", status_code=204)
async def post_finish(session_id: uuid.UUID, db: AsyncSession = Depends(get_db)) -> Response:
    await load_active_session(db, session_id)
    await purge_session(db, session_id, settings)
    return Response(status_code=204)
