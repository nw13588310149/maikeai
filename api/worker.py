"""通用定时任务框架。"""
from __future__ import annotations
import logging, os, signal, socket, time
from datetime import timedelta
from typing import Callable
from sqlalchemy import delete, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from . import notify
from .billing import service as billing
from .core.db import session_scope, utcnow
from .models import Captcha, CronLock, CronLog, Order, UserSession, Workspace, WorkspaceSubscription
from .content import publishing as _publishing  # noqa: F401  租约过期时要用到发布的处理器，显式导入保证已注册
from .content.jobs import JOBS as CONTENT_JOBS
from .flow.jobs import JOBS as FLOW_JOBS
from .mk.jobs import JOBS as MK_JOBS
log = logging.getLogger('worker')
OWNER = f'{socket.gethostname()}:{os.getpid()}'

def acquire(db: Session, name: str, ttl: int) -> bool:
    now = utcnow()
    exp = now + timedelta(seconds=ttl)
    res = db.execute(
        update(CronLock)
        .where(CronLock.name == name, or_(CronLock.expires_at < now, CronLock.owner == OWNER))
        .values(owner=OWNER, expires_at=exp)
    )
    if res.rowcount == 1:
        db.commit()
        return True
    try:
        db.add(CronLock(name=name, owner=OWNER, expires_at=exp))
        db.commit()
        return True
    except IntegrityError:
        db.rollback()
        return False

def release(db: Session, name: str) -> None:
    db.execute(delete(CronLock).where(CronLock.name == name, CronLock.owner == OWNER))
    db.commit()

def job_orders(db: Session) -> int:
    from .payments import service as pay
    now = utcnow()
    n = 0
    expired = select(Order).where(
        Order.status == billing.PENDING,
        Order.expire_at <= now,
        Order.claimed_paid_at.is_(None),
    ).limit(200)
    for o in db.scalars(expired).all():
        try:
            pay.close_with_remote(db, o, 'timeout')
            n += 1
        except Exception:
            db.rollback()
            log.exception('close %s', o.order_no)
    recent = select(Order).where(
        Order.status == billing.PENDING,
        Order.merchant_id.is_not(None),
        Order.created_at >= now - timedelta(hours=2),
        Order.created_at <= now - timedelta(seconds=30),
        or_(Order.last_query_at.is_(None), Order.last_query_at <= now - timedelta(seconds=60)),
    ).limit(50)
    for o in db.scalars(recent).all():
        try:
            n += 1 if pay.query_and_settle(db, o) else 0
        except Exception:
            db.rollback()
            log.exception('query %s', o.order_no)
    return n

def job_settle(db: Session) -> int:
    from .agent import service
    n = service.settle_due(db)
    db.commit()
    return n

def job_cleanup(db: Session) -> int:
    now = utcnow()
    n = db.execute(delete(Captcha).where(Captcha.expires_at < now - timedelta(hours=1))).rowcount or 0
    old_sessions = delete(UserSession).where(
        or_(
            UserSession.expires_at < now - timedelta(days=7),
            UserSession.revoked_at < now - timedelta(days=30),
        )
    )
    n += db.execute(old_sessions).rowcount or 0
    n += db.execute(delete(CronLog).where(CronLog.created_at < now - timedelta(days=14))).rowcount or 0
    db.commit()
    return n

def job_expiry(db: Session) -> int:
    now = utcnow()
    n = 0
    for sub in db.scalars(select(WorkspaceSubscription)).all():
        left = (sub.expire_at - now).total_seconds()
        stage = 3 if left <= 0 else 2 if left <= 86400 else 1 if left <= 3 * 86400 else 0
        if stage == 0 or stage <= int(sub.remind_stage or 0):
            continue
        ws = db.get(Workspace, sub.workspace_id)
        if not ws:
            continue
        if stage == 3:
            title, body = ('订阅已到期', f'{ws.name}的订阅已到期。')
        else:
            days = 1 if stage == 2 else 3
            title, body = ('订阅即将到期', f'{ws.name}的订阅将在 {days} 天内到期，请及时续费。')
        if notify.send(db, ws.owner_id, 'billing', title, body, '/billing', f'workspace-expiry:{sub.id}:{sub.expire_at:%Y%m%d}:{stage}'):
            n += 1
        sub.remind_stage = stage
        db.commit()
    return n

def _every(seconds: int) -> int:
    return min(seconds, 3) if os.getenv('WORKER_FAST') == '1' else seconds
JOBS: dict[str, tuple[int, Callable[[Session], int]]] = {
    "expiry": (_every(60), job_expiry),
    "orders": (_every(30), job_orders),
    "settle": (_every(600), job_settle),
    "cleanup": (_every(3600), job_cleanup),
}
JOBS.update({name: (_every(interval), job) for name, (interval, job) in MK_JOBS.items()})
# 运营工作台的调度任务（契约第 19 节）
# 内容的媒体制作由独立的 api.media_worker 领取，主定时进程只保留发布和清理任务。
JOBS.update({name: (_every(interval), job) for name, (interval, job) in CONTENT_JOBS.items() if name != "media_produce"})
JOBS.update({name: (_every(interval), job) for name, (interval, job) in FLOW_JOBS.items()})

def run_job(name: str) -> int | None:
    every, fn = JOBS[name]
    t0 = time.monotonic()
    with session_scope() as db:
        if not acquire(db, name, max(every * 3, 120)):
            return None
        ok = True
        rows = 0
        detail = None
        try:
            rows = fn(db) or 0
        except Exception as e:
            db.rollback()
            ok = False
            detail = repr(e)[:2000]
            log.exception('job %s failed', name)
        finally:
            db.add(CronLog(job=name, ok=ok, rows=rows, detail=detail, cost_ms=int((time.monotonic() - t0) * 1000)))
            db.commit()
            release(db, name)
        return rows

def main() -> None:
    logging.basicConfig(level=logging.INFO)
    stop = {'v': False}

    def _stop(*_):
        stop['v'] = True
    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)
    last = {}
    while not stop['v']:
        now = time.monotonic()
        for name, (every, _) in JOBS.items():
            if now - last.get(name, 0) >= every:
                last[name] = now
                run_job(name)
        time.sleep(1)
if __name__ == '__main__':
    main()
