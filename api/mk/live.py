"""实时查看（契约第 30.3 节）：账号现在在干什么。

执行端报上来两样东西：一句一句的话（`live_events`），和有人在看时的页面画面（每个账号只留最新的一张）。
商家在网页上打开某个账号的实时面板时，每次来取都把「有人在看」往后续一小段；没人看执行端就不截图。
「显示浏览器窗口」是账号上的一个开关，执行端每次上报时带回去，由它把窗口放到屏幕上。
「关闭声音」同样随上报带回去，执行端让这个浏览器不再出声。
"""

from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core.config import get_settings
from ..core.db import utcnow
from ..core.util import iso
from . import consts
from .models import Job, LiveEvent, PlatformAccount, Runner
from .utils import is_runner_online

LEVELS = ("info", "warn", "error")
EVENTS_PER_CALL = 100
EVENTS_PER_PAGE = 100
# 执行端电脑的钟和服务器差太多时，用服务器收到的时间
CLOCK_SKEW = timedelta(minutes=10)


def frame_path(account_id: int) -> Path:
    return Path(get_settings().artifact_dir) / "live" / f"{int(account_id)}.jpg"


def _event_time(value: Any, now: datetime) -> datetime:
    if isinstance(value, str) and value:
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return now
        if parsed.tzinfo is not None:
            parsed = parsed.astimezone(timezone.utc).replace(tzinfo=None)
        if abs(parsed - now) <= CLOCK_SKEW:
            return parsed
    return now


def _owned(db: Session, runner: Runner) -> dict[int, PlatformAccount]:
    rows = db.scalars(
        select(PlatformAccount).where(PlatformAccount.runner_id == runner.id, PlatformAccount.state != consts.ACCOUNT_REMOVED)
    ).all()
    return {row.id: row for row in rows}


def record(db: Session, runner: Runner, events: list[dict[str, Any]]) -> dict[str, list[int]]:
    """收下执行端报来的话，回给它：哪些账号有人在看（要截图）、哪些账号要把窗口显示出来、哪些要关掉声音。只认这个执行端自己的账号。"""
    now = utcnow()
    owned = _owned(db, runner)
    for raw in events[:EVENTS_PER_CALL]:
        account = owned.get(int(raw.get("account_id") or 0))
        text = " ".join(str(raw.get("text") or "").split())[:200]
        if account is None or not text:
            continue
        db.add(
            LiveEvent(
                workspace_id=account.workspace_id,
                account_id=account.id,
                job_id=raw.get("job_id") if isinstance(raw.get("job_id"), int) else None,
                kind=str(raw.get("kind") or "")[:24] or None,
                level=raw.get("level") if raw.get("level") in LEVELS else "info",
                text=text,
                created_at=_event_time(raw.get("at"), now),
            )
        )
    return {
        "watch": sorted(row.id for row in owned.values() if row.live_watch_until is not None and row.live_watch_until > now),
        "show": sorted(row.id for row in owned.values() if row.show_window),
        "mute": sorted(row.id for row in owned.values() if row.mute_audio),
    }


def save_frame(db: Session, runner: Runner, account_id: int, data: bytes) -> bool:
    """收一张页面画面。没人在看、不是这个执行端的账号、不是 JPEG、太大，都不收。"""
    account = _owned(db, runner).get(int(account_id))
    now = utcnow()
    if account is None or account.live_watch_until is None or account.live_watch_until <= now:
        return False
    if not data.startswith(b"\xff\xd8") or len(data) > consts.LIVE_FRAME_MAX_BYTES:
        return False
    target = frame_path(account.id)
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_suffix(".tmp")
    temp.write_bytes(data)
    os.replace(temp, target)
    return True


def drop_frame(account_id: int) -> None:
    try:
        frame_path(account_id).unlink(missing_ok=True)
    except OSError:
        pass


def current_job(db: Session, account_id: int) -> dict[str, Any] | None:
    """这个账号现在正在跑的任务（执行端已经领走、还没交结果的那个）。"""
    now = utcnow()
    job = db.scalar(
        select(Job)
        .where(Job.account_id == account_id, Job.status == consts.JOB_LEASED, Job.lease_expires_at > now)
        .order_by(Job.id.desc())
        .limit(1)
    )
    if job is None:
        return None
    out: dict[str, Any] = {"id": job.id, "kind": job.kind, "since": iso(job.leased_at)}
    progress = job.progress or {}
    if job.kind != consts.KIND_LOGIN and progress.get("stage") == "verify":
        # 网页看到这个就弹窗：请到电脑上的浏览器窗口里完成验证
        out["verify"] = {
            "reason": progress.get("verify_reason") or "平台要求验证",
            "since": progress.get("verify_since"),
            # 执行端会等多少秒；老版执行端不报，为 null，网页按默认 10 分钟算
            "wait_s": progress.get("verify_wait_s"),
            "doing": consts.VERIFY_DOING.get(job.kind, "做事"),
        }
    return out


def _frame_out(account_id: int, now: datetime) -> dict[str, Any] | None:
    try:
        stat = frame_path(account_id).stat()
    except OSError:
        return None
    taken = datetime.fromtimestamp(stat.st_mtime, timezone.utc).replace(tzinfo=None)
    return {"at": iso(taken), "fresh": (now - taken).total_seconds() <= consts.LIVE_FRAME_FRESH_SECONDS}


def event_out(row: LiveEvent) -> dict[str, Any]:
    return {"id": row.id, "job_id": row.job_id, "kind": row.kind, "level": row.level, "text": row.text, "at": iso(row.created_at)}


def live_out(db: Session, account: PlatformAccount, *, after: int = 0, watch: bool = False) -> dict[str, Any]:
    """实时面板要的全部东西。watch=True 表示面板开着：把「有人在看」往后续一段，执行端才会接着截图。"""
    now = utcnow()
    if watch:
        account.live_watch_until = now + timedelta(seconds=consts.LIVE_WATCH_SECONDS)
    stmt = select(LiveEvent).where(LiveEvent.account_id == account.id)
    if after > 0:
        stmt = stmt.where(LiveEvent.id > after)
    rows = list(db.scalars(stmt.order_by(LiveEvent.id.desc()).limit(EVENTS_PER_PAGE)).all())
    rows.reverse()
    runner = db.get(Runner, account.runner_id) if account.runner_id else None
    return {
        "account_id": account.id,
        "runner_online": is_runner_online(runner),
        "job": current_job(db, account.id),
        "events": [event_out(row) for row in rows],
        "last_id": rows[-1].id if rows else after,
        "frame": _frame_out(account.id, now),
        "show_window": bool(account.show_window),
        "mute_audio": bool(account.mute_audio),
    }
