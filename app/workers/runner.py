"""Redis wakeup loop. Each wakeup parses a session or claims one batch."""

from __future__ import annotations

import asyncio
import contextlib
import signal
import sys
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx
import structlog
from redis.asyncio import Redis
from sqlalchemy import func, select

from app.core.config import Settings, get_settings
from app.core.logging import configure_logging
from app.core.status import RetrievalStatus, SessionStatus
from app.core.time import utcnow
from app.db.models import Session
from app.db.session import SessionLocal
from app.retrieval.http import HttpFetcher
from app.services.cleanup import drop_idle_sessions, open_session_ids, sweep
from app.services.grouping import processing_chunk_size
from app.services.pipeline import (
    DISK_LIMIT_ERROR,
    apply_outcomes,
    bump_progress,
    claim_batch,
    fail_pending,
    finished_templates,
    parse_session,
    refresh_progress,
    regroup_session,
    release_stale_locks,
    remaining_work,
    reused_outcome,
)
from app.services.processor import DISK_FULL, DiskBudget, Download, ProcessOutcome, fetch_asset, hash_asset
from app.services.queue import WAKE_QUEUE, enqueue
from app.services.storage import directory_size, ensure_layout, session_root
from app.services.url_cache import CachedCreative, lookup, store

log = structlog.get_logger()


def _touch_heartbeat(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(str(time.time()), encoding="utf-8")


async def finish_if_idle(redis: Redis, session_id: uuid.UUID, settings: Settings) -> None:
    lock_key = f"yami:group:{session_id}"
    locked = await redis.set(lock_key, "1", nx=True, ex=600)
    if not locked:
        return
    try:
        async with SessionLocal() as db:
            session = await db.get(Session, session_id, with_for_update=True)
            if session is None or session.status not in {SessionStatus.PROCESSING, SessionStatus.GROUPING}:
                return
            pending, processing = await remaining_work(db, session_id)
            if pending or processing:
                if session.status == SessionStatus.GROUPING:
                    session.status = SessionStatus.PROCESSING
                    session.updated_at = utcnow()
                    await db.commit()
                return
            session.status = SessionStatus.GROUPING
            session.updated_at = utcnow()
            await db.commit()
            await regroup_session(db, session_id, settings)
            ready = await db.get(Session, session_id)
            if ready is None:
                return
            await refresh_progress(db, ready)
            ready.status = SessionStatus.READY
            ready.updated_at = utcnow()
            grouped = ready.grouped_count
            await db.commit()
            log.info("session_ready", session_id=str(session_id), groups=grouped)
    finally:
        await redis.delete(lock_key)


async def run_parse(redis: Redis, session_id: uuid.UUID, settings: Settings) -> None:
    lock_key = f"yami:parse:{session_id}"
    locked = await redis.set(lock_key, "1", nx=True, ex=settings.processing_lock_seconds)
    if not locked:
        return
    try:
        status: str | None = None
        async with SessionLocal() as db:
            await parse_session(db, session_id, settings)
            session = await db.get(Session, session_id)
            if session is not None:
                status = session.status
        if status == SessionStatus.PROCESSING:
            await enqueue(redis, session_id, times=4)
    finally:
        await redis.delete(lock_key)


async def _outcome_from_cache(
    asset_id: uuid.UUID,
    session_id: uuid.UUID,
    cached: CachedCreative,
    disk: DiskBudget,
    settings: Settings,
) -> ProcessOutcome | None:
    if disk.exhausted or not await disk.reserve(len(cached.thumbnail)):
        return ProcessOutcome(asset_id=asset_id, status=RetrievalStatus.FAILED, error=DISK_FULL)
    root = session_root(settings.data_dir, session_id)
    ensure_layout(root)
    thumbnail = root / "thumbnails" / f"{asset_id}.webp"
    try:
        await asyncio.to_thread(thumbnail.write_bytes, cached.thumbnail)
    except OSError:
        log.exception("cache_thumbnail_failed", asset_id=str(asset_id))
        return None
    return ProcessOutcome(
        asset_id=asset_id,
        status=RetrievalStatus.OK,
        media_type=cached.media_type,
        phash=cached.phash,
        dhash=cached.dhash,
        thumbnail_path=str(thumbnail.resolve()),
        ocr_text=cached.ocr_text,
    )


async def _remember(settings: Settings, source_url: str, body: bytes, outcome: ProcessOutcome) -> None:
    thumbnail_path = outcome.thumbnail_path
    phash = outcome.phash
    dhash = outcome.dhash
    if thumbnail_path is None or phash is None or dhash is None:
        return
    try:
        thumbnail = await asyncio.to_thread(Path(thumbnail_path).read_bytes)
        await asyncio.to_thread(
            store,
            settings.cache_dir,
            source_url,
            body=body,
            thumbnail=thumbnail,
            media_type=outcome.media_type,
            phash=phash,
            dhash=dhash,
            ocr_text=outcome.ocr_text,
            high_water=settings.cache_disk_high_water,
        )
    except Exception:
        log.exception("cache_store_failed", url=source_url)


def _finished(asset_id: uuid.UUID, fetched: Download) -> ProcessOutcome:
    if fetched.outcome is not None:
        return fetched.outcome
    return ProcessOutcome(asset_id=asset_id, status=RetrievalStatus.FAILED, error="No usable image")


async def run_batch(
    redis: Redis,
    session_id: uuid.UUID,
    fetcher: HttpFetcher,
    settings: Settings,
    hash_pool: ThreadPoolExecutor,
) -> None:
    claimed: list[tuple[uuid.UUID, uuid.UUID, str, str]] = []
    reused: list[ProcessOutcome] = []
    over_budget = False
    used = 0
    async with SessionLocal() as db:
        session = await db.get(Session, session_id)
        if session is None or session.status != SessionStatus.PROCESSING:
            return
        await release_stale_locks(db, session_id, older_than_seconds=settings.processing_lock_seconds)
        await db.commit()
        used = directory_size(session_root(settings.data_dir, session_id))
        if used >= settings.max_session_disk_bytes:
            await fail_pending(db, session_id, DISK_LIMIT_ERROR)
            current = await db.get(Session, session_id)
            if current is not None:
                current.error = DISK_LIMIT_ERROR
                current.updated_at = utcnow()
            await db.commit()
            over_budget = True
        else:
            claimed_rows = await claim_batch(
                db,
                session_id,
                processing_chunk_size(session.asset_count, small_batch=settings.batch_size),
            )
            claimed = [(asset.id, asset.session_id, asset.source_url, asset.platform) for asset in claimed_rows]
            templates = await finished_templates(db, session_id, [item[2] for item in claimed])
            download: list[tuple[uuid.UUID, uuid.UUID, str, str]] = []
            for item in claimed:
                template = templates.get(item[2])
                if template is None:
                    download.append(item)
                else:
                    reused.append(reused_outcome(item[0], template))
            claimed = download
            over_budget = False
    if over_budget:
        await finish_if_idle(redis, session_id, settings)
        return
    if not claimed and not reused:
        await finish_if_idle(redis, session_id, settings)
        return

    disk = DiskBudget(used, settings.max_session_disk_bytes)
    worker_slots = asyncio.Semaphore(settings.worker_concurrency)
    save_lock = asyncio.Lock()
    stats = {"cache_hits": 0}

    async def save_outcomes(finished: list[ProcessOutcome]) -> None:
        if not finished:
            return
        async with save_lock:
            async with SessionLocal() as db:
                deltas = await apply_outcomes(db, finished)
                for finished_session_id, (done, failed) in deltas.items():
                    await bump_progress(db, finished_session_id, done=done, failed=failed)
                if disk.exhausted or any(item.error == DISK_LIMIT_ERROR for item in finished):
                    await fail_pending(db, session_id, DISK_LIMIT_ERROR)
                    current = await db.get(Session, session_id)
                    if current is not None:
                        current.error = DISK_LIMIT_ERROR
                        await refresh_progress(db, current)
                await db.commit()

    if reused:
        await save_outcomes(reused)

    async def _one(item: tuple[uuid.UUID, uuid.UUID, str, str]) -> ProcessOutcome:
        asset_id, asset_session_id, source_url, platform = item
        if not await session_exists(asset_session_id):
            return ProcessOutcome(asset_id=asset_id, status=RetrievalStatus.FAILED, error="Session stopped")
        cached = await asyncio.to_thread(lookup, settings.cache_dir, source_url)
        if cached is not None:
            hit = await _outcome_from_cache(asset_id, asset_session_id, cached, disk, settings)
            if hit is not None:
                if hit.status == RetrievalStatus.OK:
                    stats["cache_hits"] += 1
                await save_outcomes([hit])
                return hit
        pending: list[str] | None = None
        while True:
            async with worker_slots:
                fetched = await fetch_asset(
                    asset_id=asset_id,
                    source_url=source_url,
                    platform=platform,
                    fetcher=fetcher,
                    disk=disk,
                    pending_urls=pending,
                )
                if fetched.body is None:
                    finished = _finished(asset_id, fetched)
                    await save_outcomes([finished])
                    return finished
                outcome = await hash_asset(
                    fetched,
                    asset_id=asset_id,
                    session_id=asset_session_id,
                    data_dir=settings.data_dir,
                    ocr_enabled=settings.ocr_enabled,
                    hash_max_px=settings.hash_max_px,
                    thumbnail_max_px=settings.thumbnail_max_px,
                    disk=disk,
                    executor=hash_pool,
                )
            if outcome is not None:
                if (
                    outcome.status == RetrievalStatus.OK
                    and outcome.phash is not None
                    and outcome.dhash is not None
                    and outcome.thumbnail_path
                    and fetched.body is not None
                ):
                    await _remember(settings, source_url, fetched.body, outcome)
                await save_outcomes([outcome])
                return outcome
            pending = fetched.remaining_urls
            if not pending:
                failed = ProcessOutcome(
                    asset_id=asset_id,
                    status=RetrievalStatus.FAILED,
                    error="Preview image was only a placeholder",
                )
                await save_outcomes([failed])
                return failed

    downloaded = list(await asyncio.gather(*(_one(item) for item in claimed))) if claimed else []
    outcomes = [*reused, *downloaded]
    async with SessionLocal() as db:
        if disk.exhausted or any(item.error == DISK_LIMIT_ERROR for item in outcomes):
            await fail_pending(db, session_id, DISK_LIMIT_ERROR)
            current = await db.get(Session, session_id)
            if current is not None:
                current.error = DISK_LIMIT_ERROR
        current = await db.get(Session, session_id)
        if current is not None:
            await refresh_progress(db, current)
        await db.commit()
        pending, _processing = await remaining_work(db, session_id)
    ok_count = sum(1 for item in outcomes if item.status == RetrievalStatus.OK)
    log.info(
        "batch_processed",
        session_id=str(session_id),
        assets=len(outcomes),
        ok=ok_count,
        cache_hits=stats["cache_hits"],
    )
    if pending:
        await enqueue(redis, session_id)
    else:
        await finish_if_idle(redis, session_id, settings)


async def handle_wakeup(
    redis: Redis,
    session_id: uuid.UUID,
    fetcher: HttpFetcher,
    settings: Settings,
    hash_pool: ThreadPoolExecutor,
) -> None:
    async with SessionLocal() as db:
        session = await db.get(Session, session_id)
        if session is None or session.expires_at <= utcnow():
            return
        status = session.status
    if status in {SessionStatus.CREATED, SessionStatus.PARSING}:
        await run_parse(redis, session_id, settings)
    elif status == SessionStatus.GROUPING:
        await finish_if_idle(redis, session_id, settings)
    elif status == SessionStatus.PROCESSING:
        await run_batch(redis, session_id, fetcher, settings, hash_pool)


async def session_exists(session_id: uuid.UUID) -> bool:
    async with SessionLocal() as db:
        found = await db.scalar(select(Session.id).where(Session.id == session_id))
        return found is not None


async def _created_session_id() -> uuid.UUID | None:
    async with SessionLocal() as db:
        return await db.scalar(
            select(Session.id)
            .where(Session.status == SessionStatus.CREATED, Session.expires_at > func.now())
            .order_by(Session.created_at)
            .limit(1)
        )


async def rescue(redis: Redis) -> None:
    async with SessionLocal() as db:
        session_ids = await open_session_ids(db)
    for session_id in session_ids:
        await enqueue(redis, session_id)


async def _heartbeat_loop(path: Path, stop: asyncio.Event) -> None:
    while not stop.is_set():
        _touch_heartbeat(path)
        try:
            await asyncio.wait_for(stop.wait(), timeout=5)
        except TimeoutError:
            continue


async def _sweep_loop(settings: Settings, stop: asyncio.Event) -> None:
    while not stop.is_set():
        try:
            async with SessionLocal() as db:
                removed = await sweep(db, settings)
            if removed:
                log.info("sweep_complete", removed=removed)
        except Exception:
            log.exception("sweep_failed")
        try:
            await asyncio.wait_for(stop.wait(), timeout=settings.sweeper_interval_seconds)
        except TimeoutError:
            continue


async def worker_loop(settings: Settings | None = None) -> None:
    settings = settings or get_settings()
    configure_logging()
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    redis = Redis.from_url(settings.redis_url, decode_responses=True)
    timeout = httpx.Timeout(settings.http_timeout_seconds, connect=10.0)
    limits = httpx.Limits(
        max_connections=settings.worker_concurrency,
        max_keepalive_connections=settings.worker_concurrency,
    )
    client = httpx.AsyncClient(timeout=timeout, limits=limits, follow_redirects=False)
    fetcher = HttpFetcher(client, settings)
    stop = asyncio.Event()
    if sys.platform != "win32":
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            loop.add_signal_handler(sig, stop.set)
    sweeper = asyncio.create_task(_sweep_loop(settings, stop))
    heartbeat = asyncio.create_task(_heartbeat_loop(settings.heartbeat_path, stop))
    last_rescue = 0.0
    last_idle = 0.0
    hash_pool = ThreadPoolExecutor(max_workers=settings.hash_concurrency, thread_name_prefix="yami-hash")
    inflight: set[asyncio.Task] = set()
    started: set[uuid.UUID] = set()
    wake_slots = asyncio.Semaphore(2)

    def _forget(session_id: uuid.UUID, task: asyncio.Task) -> None:
        inflight.discard(task)
        started.discard(session_id)

    def _start(session_id: uuid.UUID) -> None:
        if session_id in started:
            return
        started.add(session_id)
        task = asyncio.create_task(_wake(session_id))
        inflight.add(task)
        task.add_done_callback(lambda done, sid=session_id: _forget(sid, done))

    async def _wake(session_id: uuid.UUID) -> None:
        async with wake_slots:
            try:
                await handle_wakeup(redis, session_id, fetcher, settings, hash_pool)
            except Exception:
                log.exception("wakeup_failed", session_id=str(session_id))
                await enqueue(redis, session_id)
    log.info(
        "worker_started",
        concurrency=settings.worker_concurrency,
        hash_concurrency=settings.hash_concurrency,
        batch_size=settings.batch_size,
    )
    try:
        while not stop.is_set():
            waiting_id = await _created_session_id()
            if waiting_id is not None:
                _start(waiting_id)
            item = await redis.blpop([WAKE_QUEUE], timeout=2)  # type: ignore[misc]
            if item:
                _key, raw_id = item
                try:
                    session_id = uuid.UUID(str(raw_id))
                except ValueError:
                    log.warning("bad_wakeup", value=raw_id)
                else:
                    _start(session_id)
            now = time.monotonic()
            if now - last_idle >= 15:
                last_idle = now
                try:
                    async with SessionLocal() as db:
                        await drop_idle_sessions(db, settings)
                except Exception:
                    log.exception("idle_sweep_failed")
            if now - last_rescue >= 30:
                last_rescue = now
                try:
                    await rescue(redis)
                except Exception:
                    log.exception("rescue_failed")
    finally:
        stop.set()
        sweeper.cancel()
        heartbeat.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await sweeper
        with contextlib.suppress(asyncio.CancelledError):
            await heartbeat
        await client.aclose()
        await redis.aclose()
        for task in inflight:
            task.cancel()
        hash_pool.shutdown(wait=False, cancel_futures=True)
        log.info("worker_stopped")
