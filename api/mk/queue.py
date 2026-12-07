"""执行端任务队列。"""

from __future__ import annotations

import math
import random
import secrets
from datetime import datetime, timedelta
from typing import Iterable

from sqlalchemy import Select, select
from sqlalchemy.orm import Session

from ..core.db import utcnow
from ..core.errors import AppError
from . import consts
from .models import Job, OutreachAction, PlatformAccount


_LEASE_EXPIRED_HANDLERS: dict[str, callable] = {}
_LEASED_HANDLERS: dict[str, callable] = {}
_CANCELLED_HANDLERS: dict[str, callable] = {}


def register_cancelled_handler(kind: str, handler) -> None:
    """注册「排队中的任务被取消」的处理器：账号风控暂停、登录失效时，内容域把发布记录退回已排期。"""
    _CANCELLED_HANDLERS[kind] = handler


def _after_cancel(db: Session, job: Job) -> None:
    handler = _CANCELLED_HANDLERS.get(job.kind)
    if handler:
        handler(db, job)


def register_lease_expired_handler(kind: str, handler) -> None:
    """注册营销任务租约过期处理器，避免营销队列反向依赖内容域。"""
    _LEASE_EXPIRED_HANDLERS[kind] = handler


def register_leased_handler(kind: str, handler) -> None:
    """注册任务领取处理器，供内容域同步发布状态。"""
    _LEASED_HANDLERS[kind] = handler


def _lease_seconds(kind: str, payload: dict) -> int:
    if kind == consts.KIND_LOGIN:
        timeout_s = int(payload.get("timeout_s") or consts.LOGIN_TIMEOUT_SECONDS)
        return timeout_s + consts.LOGIN_LEASE_EXTRA_SECONDS
    if kind == consts.KIND_BROWSE:
        return int(payload.get("minutes") or 0) * 60 + 120
    base = consts.JOB_LEASE_SECONDS.get(kind, 180)
    limit = int(payload.get("limit") or 0)
    # 原来的上限（评论 200 条、内容 30 条）以内用原来的租约；更多的按量加时间：评论约半秒一条，内容约三分之一秒一条
    if kind == consts.KIND_FETCH_COMMENTS and limit > 200:
        return min(consts.READ_LEASE_MAX_SECONDS, base + (limit - 200) // 2)
    if kind in (consts.KIND_SEARCH, consts.KIND_USER_POSTS) and limit > 30:
        return min(consts.READ_LEASE_MAX_SECONDS, base + (limit - 30) // 3)
    return base


def _max_attempts(kind: str) -> int:
    if kind in consts.WRITE_KINDS or kind == consts.KIND_LOGIN:
        return 1
    if kind in consts.READ_KINDS:
        return 2
    return 1


def enqueue(
    db: Session,
    *,
    kind: str,
    account: PlatformAccount,
    payload: dict,
    ref_type: str | None = None,
    ref_id: int | None = None,
    run_after: datetime | None = None,
    dedupe_key: str | None = None,
) -> Job:
    """创建任务；dedupe_key 已存在时直接返回旧任务。"""
    if dedupe_key:
        old = db.scalar(select(Job).where(Job.dedupe_key == dedupe_key))
        if old:
            return old
    if account.runner_id is None:
        raise AppError("账号还没有绑定执行端", code="runner_required")
    action = consts.JOB_ACTION.get(kind)
    if action:
        from .grants import gate_reason

        reason = gate_reason(db, account, action)
        if reason:
            raise AppError(reason[1], code="grant_required", status=403)
    job = Job(
        workspace_id=account.workspace_id,
        account_id=account.id,
        runner_id=account.runner_id,
        kind=kind,
        payload=payload,
        status=consts.JOB_QUEUED,
        priority=consts.JOB_PRIORITY.get(kind, 9),
        run_after=run_after or utcnow(),
        lease_seconds=_lease_seconds(kind, payload),
        max_attempts=_max_attempts(kind),
        ref_type=ref_type,
        ref_id=ref_id,
        dedupe_key=dedupe_key,
    )
    db.add(job)
    db.flush()
    return job


def _lease_query(runner_id: int, now: datetime) -> Select[tuple[Job]]:
    return (
        select(Job)
        .where(
            Job.runner_id == runner_id,
            Job.status == consts.JOB_QUEUED,
            Job.run_after <= now,
        )
        .order_by(Job.priority, Job.run_after, Job.id)
    )


def _read_units(leased_at: datetime, finished_at: datetime | None, now: datetime) -> int:
    seconds = ((finished_at or now) - leased_at).total_seconds()
    return max(1, math.ceil(seconds / consts.READ_UNIT_SECONDS))


def read_wait(db: Session, account_id: int, now: datetime) -> datetime | None:
    """账号最近一小时的读取次数（read_per_hour）用完了，返回最早什么时候能再读；没用完、不限时返回 None。"""
    from .limits import read_limit

    account = db.get(PlatformAccount, account_id)
    limit = read_limit(db, account) if account else 0
    if limit <= 0:
        return None
    rows = db.execute(
        select(Job.leased_at, Job.finished_at)
        .where(Job.account_id == account_id, Job.kind.in_(consts.SCAN_READ_KINDS), Job.leased_at >= now - timedelta(hours=1))
        .order_by(Job.leased_at)
    ).all()
    if sum(_read_units(leased, finished, now) for leased, finished in rows) < limit:
        return None
    return rows[0][0] + timedelta(hours=1)


def lease_jobs(db: Session, *, runner_id: int, max_jobs: int, busy_accounts: Iterable[int] = ()) -> list[Job]:
    """给执行端领取任务；同账号串行，一次最多发一个。找客户的读任务受账号的 read_per_hour 限速，用完了就往后排。"""
    now = utcnow()
    busy = {int(item) for item in busy_accounts}
    waits: dict[int, datetime | None] = {}
    leased_accounts = {
        row[0]
        for row in db.execute(
            select(Job.account_id).where(
                Job.runner_id == runner_id,
                Job.status == consts.JOB_LEASED,
                Job.account_id.is_not(None),
                Job.lease_expires_at > now,
            )
        ).all()
    }
    query = _lease_query(runner_id, now)
    if db.bind and db.bind.dialect.name == "postgresql":
        query = query.with_for_update(skip_locked=True)
    out: list[Job] = []
    seen_accounts: set[int] = set()
    for job in db.scalars(query.limit(max(max_jobs * 5, max_jobs))).all():
        account_id = int(job.account_id or 0)
        if account_id and (account_id in busy or account_id in leased_accounts or account_id in seen_accounts):
            continue
        if account_id and job.kind in consts.SCAN_READ_KINDS:
            if account_id not in waits:
                waits[account_id] = read_wait(db, account_id, now)
            wait = waits[account_id]
            if wait is not None:
                # 挪出这一轮的候选，免得一大串等着限速的读任务把后面别的任务挡住
                job.run_after = max(wait, now) + timedelta(seconds=random.randint(5, 60))
                continue
        job.status = consts.JOB_LEASED
        job.lease_token = secrets.token_hex(16)
        job.leased_at = now
        job.lease_expires_at = now + timedelta(seconds=job.lease_seconds)
        job.attempts = int(job.attempts or 0) + 1
        if job.kind in consts.WRITE_KINDS and job.ref_type == "action" and job.ref_id:
            action = db.get(OutreachAction, job.ref_id)
            if action and action.state == consts.ACTION_QUEUED:
                action.state = consts.ACTION_SENDING
        handler = _LEASED_HANDLERS.get(job.kind)
        if handler:
            handler(db, job)
        out.append(job)
        if account_id:
            seen_accounts.add(account_id)
        if len(out) >= max_jobs:
            break
    db.flush()
    return out


def cancel_queued(
    db: Session,
    *,
    account_id: int,
    kinds: Iterable[str] | None = None,
    write_only: bool = False,
) -> int:
    """取消账号尚未领取的任务；写任务动作退回 approved。"""
    stmt = select(Job).where(Job.account_id == account_id, Job.status == consts.JOB_QUEUED)
    if kinds is not None:
        stmt = stmt.where(Job.kind.in_(list(kinds)))
    if write_only:
        stmt = stmt.where(Job.kind.in_(consts.WRITE_KINDS))
    count = 0
    for job in db.scalars(stmt).all():
        job.status = consts.JOB_CANCELLED
        job.finished_at = utcnow()
        count += 1
        if job.kind in consts.WRITE_KINDS and job.ref_type == "action" and job.ref_id:
            action = db.get(OutreachAction, job.ref_id)
            if action and action.state in (consts.ACTION_QUEUED, consts.ACTION_SENDING):
                action.state = consts.ACTION_APPROVED
                action.job_id = None
        _after_cancel(db, job)
    db.flush()
    return count


def cancel_jobs(
    db: Session,
    *,
    account_id: int,
    kinds: Iterable[str] | None = None,
    statuses: Iterable[str] = (consts.JOB_QUEUED,),
    write_only: bool = False,
) -> int:
    """取消账号指定状态的任务；用于重新登录时作废已领取任务。"""
    stmt = select(Job).where(Job.account_id == account_id, Job.status.in_(list(statuses)))
    if kinds is not None:
        stmt = stmt.where(Job.kind.in_(list(kinds)))
    if write_only:
        stmt = stmt.where(Job.kind.in_(consts.WRITE_KINDS))
    count = 0
    for job in db.scalars(stmt).all():
        job.status = consts.JOB_CANCELLED
        job.finished_at = utcnow()
        count += 1
        if job.kind in consts.WRITE_KINDS and job.ref_type == "action" and job.ref_id:
            action = db.get(OutreachAction, job.ref_id)
            if action and action.state in (consts.ACTION_QUEUED, consts.ACTION_SENDING):
                action.state = consts.ACTION_APPROVED
                action.job_id = None
        _after_cancel(db, job)
    db.flush()
    return count


def expire_leases(db: Session, now: datetime | None = None) -> int:
    """处理租约过期：读任务可重排，写任务不自动重试。"""
    now = now or utcnow()
    count = 0
    rows = db.scalars(
        select(Job).where(Job.status == consts.JOB_LEASED, Job.lease_expires_at <= now).order_by(Job.id)
    ).all()
    for job in rows:
        count += 1
        if job.kind in consts.WRITE_KINDS:
            job.status = consts.JOB_UNCERTAIN
            job.error_code = consts.ERR_TIMEOUT
            job.error = "任务租约已过期，发送结果不确定"
            job.finished_at = now
            _mark_action_uncertain(db, job)
            handler = _LEASE_EXPIRED_HANDLERS.get(job.kind)
            if handler:
                handler(db, job)
        elif job.kind in consts.READ_KINDS and int(job.attempts or 0) < int(job.max_attempts or 1):
            job.status = consts.JOB_QUEUED
            job.lease_token = None
            job.leased_at = None
            job.lease_expires_at = None
            job.run_after = now + timedelta(seconds=30)
        else:
            job.status = consts.JOB_FAILED
            job.error_code = consts.ERR_TIMEOUT
            job.error = "任务租约已过期"
            job.finished_at = now
            job.progress = None
            if job.kind == consts.KIND_USER_POSTS and job.ref_type == "campaign":
                from .discover import follow_benchmark

                follow_benchmark(db, job, now)
            if job.kind == consts.KIND_LOGIN and job.account_id:
                account = db.get(PlatformAccount, job.account_id)
                if account and account.state != consts.ACCOUNT_REMOVED:
                    account.state = consts.ACCOUNT_NEED_LOGIN
                    account.status_note = "登录任务已超时，请重新登录"
    db.flush()
    return count


def _mark_action_uncertain(db: Session, job: Job) -> None:
    if job.ref_type != "action" or not job.ref_id:
        return
    action = db.get(OutreachAction, job.ref_id)
    if action:
        action.state = consts.ACTION_UNCERTAIN
        action.error_code = consts.ERR_TIMEOUT
        action.error = "任务租约已过期，发送结果不确定"
        from .grants import sync_action_activity

        sync_action_activity(db, action, consts.ACTIVITY_UNCERTAIN)
