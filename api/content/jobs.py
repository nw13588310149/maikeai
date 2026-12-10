"""内容与发布的调度任务（契约第 19 节）。`api/worker.py` 把 `JOBS` 合并进自己的任务表。"""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core.db import utcnow
from ..core.errors import AppError
from ..media import get_storage
from ..mk import consts as mk_consts
from ..mk import platforms
from ..mk.grants import check_and_record
from ..mk.limits import can_dispatch_account, effective_limits
from ..mk.models import PlatformAccount, Runner
from ..mk.utils import is_runner_online
from ..models import Workspace, WorkspaceSubscription
from ..workspaces.service import is_active
from . import consts
from .assets import preview_path_for
from .models import Asset, ContentItem, Publication, RenderJob
from .pipeline import StillWorking, produce_item, tag_asset
from .prefs import get_prefs
from .publishing import enqueue_publication
from .scheduling import reschedule_missed, schedule_missing

log = logging.getLogger("content.jobs")

# 任务名 → （间隔秒数，任务函数）
JOBS: dict[str, tuple[int, Callable[[Session], int]]] = {}


def flow_publish(db: Session, now: datetime | None = None) -> int:
    """一、给已确认但还没排期的内容补排期；二、到点的排期逐个账号检查，条件全部满足才下发一条 publish 任务。

    条件（契约第 19 节）：订阅有效、工作流没暂停、账号 `active` 且平台开放了发布、执行端在线、在活跃时段内、
    今日发布数未到上限、距上次发布已过 `publish_gap_s`、该账号没有排队中或执行中的写任务。不满足的留到下次，不改状态。
    """
    now = now or utcnow()
    count = 0
    for workspace in db.scalars(select(Workspace)).all():
        subscription = db.scalar(select(WorkspaceSubscription).where(WorkspaceSubscription.workspace_id == workspace.id))
        if not is_active(subscription):
            continue
        if get_prefs(db, workspace.id).paused:
            continue
        schedule_missing(db, workspace.id, now)
        rows = db.scalars(
            select(Publication).where(Publication.workspace_id == workspace.id, Publication.state == consts.PUB_SCHEDULED, Publication.scheduled_at <= now).order_by(Publication.scheduled_at, Publication.id)
        ).all()
        for publication in rows:
            account = db.get(PlatformAccount, publication.account_id)
            if not account or account.state != mk_consts.ACCOUNT_ACTIVE:
                continue
            # 错过时段太久的顺延到下一个时段，不在半夜之类的钟点补发
            if reschedule_missed(db, publication, now):
                continue
            if not platforms.has_capability(db, account.platform, mk_consts.CAPABILITY_PUBLISH):
                continue
            runner = db.get(Runner, account.runner_id) if account.runner_id else None
            if not is_runner_online(runner):
                continue
            # 契约第 28 节：发布授权和当天次数，不满足的记一条 skipped（总开关不管发布）
            if not check_and_record(db, account, "publish", now=now, workspace=workspace):
                continue
            # 执行位、活跃时段、当日上限、没有排队或执行中的写任务（下发一条之后，同账号的下一条会被这里挡住）
            if not can_dispatch_account(db, account, mk_consts.KIND_PUBLISH, workspace_settings=workspace.settings or {}, now=now):
                continue
            gap = int(effective_limits(db, account).get("publish_gap_s", 1800) or 0)
            last = db.scalar(
                select(Publication.published_at).where(Publication.account_id == account.id, Publication.state.in_((consts.PUB_PUBLISHED, consts.PUB_UNCERTAIN)), Publication.published_at.is_not(None)).order_by(Publication.published_at.desc()).limit(1)
            )
            if last and (now - last).total_seconds() < gap:
                continue
            enqueue_publication(db, publication, now)
            # 会话关了自动 flush：先写下去，同一轮里后面的记录才看得见这个账号已经有写任务
            db.flush()
            count += 1
        db.commit()
    return count


def media_cleanup(db: Session, now: datetime | None = None) -> int:
    """清理过期软删除素材，并释放卡住的媒体任务。"""
    now = now or utcnow()
    count = 0
    storage = get_storage()
    for asset in db.scalars(select(Asset).where(Asset.deleted_at.is_not(None), Asset.deleted_at <= now - timedelta(days=7))).all():
        live = db.scalars(select(ContentItem).where(ContentItem.workspace_id == asset.workspace_id, ContentItem.status != consts.CONTENT_ARCHIVED)).all()
        if any(asset.id in (item.asset_ids or []) or item.cover_asset_id == asset.id or item.video_asset_id == asset.id for item in live):
            continue
        storage.delete(asset.path)
        preview_path_for(storage.local_path(asset.path)).unlink(missing_ok=True)
        if asset.thumb_path:
            storage.delete(asset.thumb_path)
        db.delete(asset)
        count += 1
    for job in db.scalars(select(RenderJob).where(RenderJob.status == consts.RENDER_RUNNING, RenderJob.locked_at <= now - timedelta(seconds=consts.RENDER_LOCK_SECONDS))).all():
        if int(job.attempts or 0) < int(job.max_attempts or 1):
            job.status = consts.RENDER_QUEUED
            job.locked_at = None
            job.locked_by = None
            job.run_after = now
        else:
            job.status = consts.RENDER_FAILED
            job.error = "媒体任务超时，请重新生成"
            job.finished_at = now
            if job.content_id:
                content = db.get(ContentItem, job.content_id)
                if content and content.status == consts.CONTENT_GENERATING:
                    content.status = consts.CONTENT_FAILED
                    content.error = job.error
        count += 1
    db.commit()
    return count


def media_produce(db: Session, now: datetime | None = None) -> int:
    """处理排队中的媒体任务：`produce` 制作一条内容，`tag` 分析一个素材。

    每个任务跑一轮就返回。AI 视频的画面还在服务商那边生成时，任务放回队列、过几秒再查，不在这里等，
    所以不会把 worker 的主循环卡住（独立的媒体进程由 P4 做，到时直接领这同一张表里的任务）。
    """
    now = now or utcnow()
    jobs = db.scalars(
        select(RenderJob).where(RenderJob.kind.in_((consts.RENDER_PRODUCE, consts.RENDER_TAG)), RenderJob.status == consts.RENDER_QUEUED, RenderJob.run_after <= now).order_by(RenderJob.id).limit(3)
    ).all()
    count = 0
    for job in jobs:
        job_id = job.id
        job.status = consts.RENDER_RUNNING
        job.locked_at = now
        job.attempts = int(job.attempts or 0) + 1
        db.commit()
        waiting = False
        error: str | None = None
        transient = False
        try:
            if job.kind == consts.RENDER_TAG:
                tag_asset(db, int(job.asset_id))
            else:
                produce_item(db, int(job.content_id))
        except StillWorking:
            waiting = True
        except Exception as exc:
            db.rollback()
            log.exception("媒体任务 %s 失败", job_id)
            error = str(getattr(exc, "message", "") or exc)[:300] or "任务没有完成"
            # 业务上明确做不了的（额度用完、没有素材、当天段数用完）再试也一样；其余的（服务商、模型一时出错）值得再试一次
            transient = not isinstance(exc, AppError)
        job = db.get(RenderJob, job_id)
        if job is None:
            continue
        job.locked_at = None
        if waiting:
            # 还在等服务商：不算一次尝试，过几秒再来查
            job.status = consts.RENDER_QUEUED
            job.attempts = max(0, int(job.attempts or 1) - 1)
            job.run_after = utcnow() + timedelta(seconds=consts.VIDEO_POLL_SECONDS)
        elif error is None:
            job.status = consts.RENDER_DONE
            job.finished_at = utcnow()
            job.result = {"content_id": job.content_id} if job.content_id else {"asset_id": job.asset_id}
            job.error = None
        else:
            retry = transient and int(job.attempts or 0) < int(job.max_attempts or 1)
            job.status = consts.RENDER_QUEUED if retry else consts.RENDER_FAILED
            job.error = error
            job.finished_at = None if retry else utcnow()
            if retry:
                job.run_after = utcnow() + timedelta(seconds=30)
                content = db.get(ContentItem, job.content_id) if job.content_id else None
                if content is not None and content.status == consts.CONTENT_FAILED:
                    # 还会自动再试一次：这期间界面上仍然是制作中，不让商家看到一闪而过的失败
                    content.status = consts.CONTENT_GENERATING
                    content.error = None
        db.commit()
        count += 1
    return count


JOBS.update({"media_produce": (5, media_produce), "flow_publish": (20, flow_publish), "media_cleanup": (3600, media_cleanup)})
