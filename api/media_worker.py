"""独立媒体进程（契约第 13.3、19、27 节）。

启动方式：`cd marketing && python -m api.media_worker`。
它领取两类任务：生成工作台的 `generations`，以及内容制作和素材分析的 `render_jobs`。
每个领取都是带条件的更新，进程崩溃后租约过期，另一个进程可以继续做。
"""

from __future__ import annotations

import logging
import os
import signal
import socket
import threading
import time
from datetime import timedelta
from pathlib import Path

from sqlalchemy import case, or_, select, update
from sqlalchemy.orm import Session

from .content import consts
from .content.assets import create_asset_from_bytes
from .content.generations import close as close_generation
from .content.generations import model_rows, units_for
from .content.mediacfg import media_config
from .content.models import Asset, ContentItem, Generation, RenderJob
from .content.pipeline import StillWorking, produce_item, tag_asset
from .core.db import session_scope, utcnow
from .core.errors import AppError
from .media import MediaError, download, generate_images, get_storage, poll_video, start_video

log = logging.getLogger("media_worker")
OWNER_PREFIX = f"{socket.gethostname()}:{os.getpid()}"


def _workers() -> int:
    try:
        return max(1, min(16, int(os.getenv("MEDIA_WORKERS", "2"))))
    except ValueError:
        return 2


def _worker_name() -> str:
    return f"{OWNER_PREFIX}:{threading.get_ident()}"


def claim_generation(db: Session, owner: str, now=None) -> int | None:
    """原子领取一条生成任务，返回 id。"""
    now = now or utcnow()
    expired = now - timedelta(seconds=consts.GEN_LEASE_SECONDS)
    eligible = or_(
        (Generation.status == consts.GEN_QUEUED) & (Generation.run_after <= now),
        (Generation.status == consts.GEN_RUNNING)
        & or_(Generation.locked_at.is_(None), Generation.locked_at <= expired),
    )
    task_id = db.scalar(select(Generation.id).where(eligible).order_by(Generation.run_after, Generation.id).limit(1))
    if task_id is None:
        return None
    attempts = case((Generation.provider_task_id.is_(None), Generation.attempts + 1), else_=Generation.attempts)
    result = db.execute(
        update(Generation)
        .where(Generation.id == task_id, eligible)
        .values(status=consts.GEN_RUNNING, locked_by=owner, locked_at=now, attempts=attempts, updated_at=now)
        .execution_options(synchronize_session=False)
    )
    if result.rowcount != 1:
        db.rollback()
        return None
    db.commit()
    return int(task_id)


def claim_render_job(db: Session, owner: str, now=None) -> int | None:
    """原子领取一条内容制作或素材分析任务。"""
    now = now or utcnow()
    expired = now - timedelta(seconds=consts.RENDER_LOCK_SECONDS)
    eligible = or_(
        (RenderJob.status == consts.RENDER_QUEUED) & (RenderJob.run_after <= now),
        (RenderJob.status == consts.RENDER_RUNNING)
        & or_(RenderJob.locked_at.is_(None), RenderJob.locked_at <= expired),
    )
    job_id = db.scalar(
        select(RenderJob.id)
        .where(eligible, RenderJob.kind.in_((consts.RENDER_PRODUCE, consts.RENDER_TAG)))
        .order_by(RenderJob.run_after, RenderJob.id)
        .limit(1)
    )
    if job_id is None:
        return None
    result = db.execute(
        update(RenderJob)
        .where(RenderJob.id == job_id, eligible)
        .values(status=consts.RENDER_RUNNING, locked_by=owner, locked_at=now, attempts=RenderJob.attempts + 1)
        .execution_options(synchronize_session=False)
    )
    if result.rowcount != 1:
        db.rollback()
        return None
    db.commit()
    return int(job_id)


def _asset_bytes(db: Session, workspace_id: int, asset_id: int | None) -> bytes | None:
    if not asset_id:
        return None
    asset = db.get(Asset, int(asset_id))
    if asset is None or asset.workspace_id != workspace_id or asset.deleted_at is not None:
        raise AppError("参考图已经不存在，请重新选择", code="asset_missing")
    return Path(get_storage().local_path(asset.path)).read_bytes()


def _model_units(db: Session, model_id: str) -> int:
    for row in model_rows(db):
        if row.get("id") == model_id:
            return max(0, int(row.get("units_each") or 0))
    return 0


def _generation_error(db: Session, generation_id: int, owner: str, exc: Exception) -> None:
    """服务商暂时失败时按次数回队列，超过次数才结束并退回额度。"""
    now = utcnow()
    row = db.get(Generation, generation_id)
    if row is None or row.locked_by != owner or row.status not in consts.GEN_ACTIVE:
        return
    message = str(getattr(exc, "message", "") or exc)[:300] or "生成没有完成，请稍后重试"
    if int(row.attempts or 0) < consts.GEN_MAX_ATTEMPTS:
        db.execute(
            update(Generation)
            .where(
                Generation.id == generation_id,
                Generation.status.in_(consts.GEN_ACTIVE),
                Generation.locked_by == owner,
            )
            .values(
                status=consts.GEN_QUEUED,
                run_after=now + timedelta(seconds=consts.GEN_RETRY_SECONDS),
                locked_by=None,
                locked_at=None,
                error=message,
                updated_at=now,
            )
            .execution_options(synchronize_session=False)
        )
        db.commit()
        return
    close_generation(db, generation_id, consts.GEN_FAILED, error=message, locked_by=owner, now=now)
    db.commit()


def _run_image(db: Session, row: Generation, owner: str) -> None:
    cfg = media_config(db)
    refs = [_asset_bytes(db, row.workspace_id, value) for value in row.ref_ids or []]
    pictures = [value for value in refs if value is not None]
    size = ""
    if row.resolution:
        from .media import image_size_for

        size = image_size_for(row.ratio, row.resolution, row.vendor_model)
    results = generate_images(
        cfg,
        row.prompt,
        model=row.vendor_model,
        size=size,
        n=int(row.count or 1),
        refs=pictures,
    )
    asset_ids: list[int] = []
    for index, result in enumerate(results, start=1):
        asset = create_asset_from_bytes(
            db,
            row.workspace_id,
            result.data,
            filename=f"generation-{row.id}-{index}.jpg",
            content_type=result.mime or "image/jpeg",
            source=consts.SOURCE_AI,
            description=row.prompt[:300],
            meta={"generation_id": row.id, "prompt": row.prompt, "model": row.model},
            draft=True,
        )
        asset_ids.append(asset.id)
    used = units_for(row.kind, _model_units(db, row.model), count=len(asset_ids))
    if not close_generation(db, row.id, consts.GEN_DONE, result_ids=asset_ids, used_units=used, locked_by=owner):
        for asset_id in asset_ids:
            asset = db.get(Asset, asset_id)
            if asset is not None:
                asset.deleted_at = utcnow()
    db.commit()


def _run_video(db: Session, row: Generation, owner: str) -> None:
    cfg = media_config(db)
    if not row.provider_task_id:
        first = _asset_bytes(db, row.workspace_id, (row.ref_ids or [None])[0])
        last = _asset_bytes(db, row.workspace_id, row.last_frame_id)
        task_id = start_video(
            cfg,
            row.prompt,
            image=first,
            last_frame=last,
            seconds=int(row.seconds or 0),
            model=row.vendor_model,
            ratio=row.ratio,
            resolution=row.resolution or "",
        )
        row.provider_task_id = task_id
        row.submitted_at = utcnow()
        row.run_after = utcnow() + timedelta(seconds=consts.GEN_POLL_SECONDS)
        row.locked_by = None
        row.locked_at = None
        db.commit()
        return

    state = poll_video(cfg, row.provider_task_id, model=row.vendor_model)
    if state.state == "pending":
        row.run_after = utcnow() + timedelta(seconds=consts.GEN_POLL_SECONDS)
        row.locked_by = None
        row.locked_at = None
        db.commit()
        return
    if state.state == "failed":
        raise MediaError(state.error or "视频没有生成成功")
    data = download(state.url, max_bytes=300 * 1024 * 1024, timeout=cfg.timeout)
    asset = create_asset_from_bytes(
        db,
        row.workspace_id,
        data,
        filename=f"generation-{row.id}.mp4",
        content_type="video/mp4",
        source=consts.SOURCE_AI,
        description=row.prompt[:300],
        meta={"generation_id": row.id, "prompt": row.prompt, "model": row.model},
        draft=True,
    )
    used = units_for(row.kind, _model_units(db, row.model), seconds=row.seconds)
    if not close_generation(db, row.id, consts.GEN_DONE, result_ids=[asset.id], used_units=used, locked_by=owner):
        asset.deleted_at = utcnow()
    db.commit()


def process_generation(generation_id: int, owner: str) -> None:
    with session_scope() as db:
        row = db.get(Generation, generation_id)
        if row is None or row.locked_by != owner or row.status != consts.GEN_RUNNING:
            return
        try:
            if row.kind == consts.GEN_IMAGE:
                _run_image(db, row, owner)
            else:
                _run_video(db, row, owner)
        except Exception as exc:
            db.rollback()
            log.exception("生成任务 %s 失败", generation_id)
            _generation_error(db, generation_id, owner, exc)


def _render_error(db: Session, job_id: int, owner: str, exc: Exception) -> None:
    row = db.get(RenderJob, job_id)
    if row is None or row.locked_by != owner:
        return
    message = str(getattr(exc, "message", "") or exc)[:300] or "制作没有完成"
    transient = not isinstance(exc, AppError)
    if transient and int(row.attempts or 0) < int(row.max_attempts or 1):
        row.status = consts.RENDER_QUEUED
        row.run_after = utcnow() + timedelta(seconds=consts.GEN_RETRY_SECONDS)
        row.error = message
        row.locked_by = None
        row.locked_at = None
        content = db.get(ContentItem, row.content_id) if row.content_id else None
        if content is not None and content.status == consts.CONTENT_FAILED:
            # 还会自动再试：这期间界面上仍然是制作中
            content.status = consts.CONTENT_GENERATING
            content.error = None
        db.commit()
        return
    row.status = consts.RENDER_FAILED
    row.error = message
    row.finished_at = utcnow()
    row.locked_by = None
    row.locked_at = None
    if row.content_id:
        content = db.get(ContentItem, row.content_id)
        if content is not None and content.status == consts.CONTENT_GENERATING:
            content.status = consts.CONTENT_FAILED
            content.error = message
    db.commit()


def process_render_job(job_id: int, owner: str) -> None:
    with session_scope() as db:
        row = db.get(RenderJob, job_id)
        if row is None or row.locked_by != owner or row.status != consts.RENDER_RUNNING:
            return
        try:
            if row.kind == consts.RENDER_TAG:
                tag_asset(db, int(row.asset_id))
            else:
                produce_item(db, int(row.content_id))
            row = db.get(RenderJob, job_id)
            if row is not None:
                row.status = consts.RENDER_DONE
                row.finished_at = utcnow()
                row.locked_by = None
                row.locked_at = None
                row.error = None
            db.commit()
        except StillWorking:
            row = db.get(RenderJob, job_id)
            if row is not None:
                # 还在等服务商：不算一次尝试
                row.status = consts.RENDER_QUEUED
                row.attempts = max(0, int(row.attempts or 1) - 1)
                row.run_after = utcnow() + timedelta(seconds=consts.VIDEO_POLL_SECONDS)
                row.locked_by = None
                row.locked_at = None
            db.commit()
        except Exception as exc:
            db.rollback()
            log.exception("内容制作任务 %s 失败", job_id)
            _render_error(db, job_id, owner, exc)


def run_once() -> int:
    """单个媒体 worker 做一轮，供测试和主循环使用。"""
    owner = _worker_name()
    with session_scope() as db:
        generation_id = claim_generation(db, owner)
    if generation_id is not None:
        process_generation(generation_id, owner)
        return 1
    with session_scope() as db:
        job_id = claim_render_job(db, owner)
    if job_id is not None:
        process_render_job(job_id, owner)
        return 1
    return 0


def _loop(stop: threading.Event) -> None:
    while not stop.is_set():
        try:
            run_once()
        except Exception:
            log.exception("媒体 worker 这一轮失败")
        stop.wait(1.0)


def main() -> None:
    logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))
    stop = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.set())
    threads = [threading.Thread(target=_loop, args=(stop,), name=f"media-{i + 1}", daemon=True) for i in range(_workers())]
    for thread in threads:
        thread.start()
    while not stop.is_set():
        time.sleep(0.5)
    for thread in threads:
        thread.join(timeout=5)


if __name__ == "__main__":
    main()
