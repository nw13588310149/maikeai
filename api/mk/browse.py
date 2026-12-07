"""浏览：日常互动的调度、浏览时的判断，以及浏览里起草、等商家确认的评论（契约第 28.1、28.5 节）。"""

from __future__ import annotations

import hashlib
import logging
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..ai import AiError
from ..ai.judging import judge_feed
from ..core.db import utcnow
from ..core.errors import AppError
from ..models import Workspace
from . import aiquota, consts
from . import usage as counters
from .grants import check_and_record, grants_of, remaining, routine_of, sync_action_activity
from .limits import _parse_minutes
from .models import Job, OutreachAction, PlatformAccount, Product, Runner
from .phase2_service import active_subscription, validate_text
from .queue import enqueue
from .utils import is_runner_online

log = logging.getLogger("mk.browse")

ENGAGE = ("like", "favorite", "follow", "comment")
# 同一账号两次浏览之间至少隔多久
SESSION_GAP_MINUTES = 60


def _brand(db: Session, workspace: Workspace | None) -> dict[str, Any]:
    brand: dict[str, Any] = {}
    if workspace is not None:
        brand["name"] = workspace.name
        if workspace.industry:
            brand["industry"] = workspace.industry
    if workspace is not None:
        product = db.scalar(select(Product).where(Product.workspace_id == workspace.id, Product.archived.is_(False)).order_by(Product.id).limit(1))
        if product is not None:
            brand["product"] = product.name
            if product.summary:
                brand["summary"] = product.summary
            if product.audience:
                brand["audience"] = product.audience[:200]
    return brand


def judge_screen(db: Session, job: Job, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """判断一屏内容。按授权和当天剩余裁剪；先确认的评论落成草稿，不返回给执行端。每次计 1 额度。"""
    account = db.get(PlatformAccount, job.account_id) if job.account_id else None
    if account is None or account.state != consts.ACCOUNT_ACTIVE or not items:
        return []
    workspace = db.get(Workspace, account.workspace_id)
    if workspace is None or workspace.automation_paused_at is not None:
        return []
    grants = grants_of(db, account)
    progress = dict(job.progress or {})
    judged = dict(progress.get("judged") or {})
    budget = (job.payload or {}).get("budget") or {}
    left: dict[str, int] = {}
    for action in ENGAGE:
        grant = grants.get(action)
        if not grant or not grant["enabled"]:
            continue
        room = remaining(db, account, action) - int(judged.get(action) or 0)
        if isinstance(budget.get(action), int):
            room = min(room, int(budget[action]) - int(judged.get(action) or 0))
        if room > 0:
            left[action] = room
    if not left:
        return []
    try:
        aiquota.ensure(db, account.workspace_id, consts.AI_UNITS_JUDGE)
    except AppError:
        return []
    clean = [
        {
            "ref": str(item.get("ref") or ""),
            "title": str(item.get("title") or "")[:120],
            "author": str(item.get("author") or "")[:60],
            "summary": str(item.get("summary") or "")[:300],
            "kind": "video" if item.get("kind") == "video" else "post",
        }
        for item in items
    ]
    topics = routine_of(account)["topics"] or list((job.payload or {}).get("topics") or [])
    try:
        raw, usage = judge_feed(aiquota.llm_config(db), _brand(db, workspace), topics, clean, list(left))
    except AiError as exc:
        log.warning("任务 %s 的判断没有拿到结果: %s", job.id, exc.__class__.__name__)
        return []
    aiquota.charge(db, account.workspace_id, consts.AI_UNITS_JUDGE, usage)
    by_ref = {str(item.get("ref")): item for item in items}
    out: list[dict[str, Any]] = []
    for entry in raw:
        action = entry["action"]
        if left.get(action, 0) <= 0:
            continue
        if action == "comment" and grants["comment"]["mode"] != consts.MODE_AUTO:
            if _draft_comment(db, account, by_ref.get(entry["ref"]) or {}, entry):
                left[action] -= 1
                judged[action] = int(judged.get(action) or 0) + 1
            continue
        left[action] -= 1
        judged[action] = int(judged.get(action) or 0) + 1
        out.append(entry)
    progress["judged"] = judged
    job.progress = progress
    return out


def _draft_comment(db: Session, account: PlatformAccount, item: dict[str, Any], entry: dict[str, Any]) -> OutreachAction | None:
    """浏览里 AI 想留的评论，先给商家看：进「等你确认」，活动记录里留一条 pending_review。"""
    url = str(item.get("url") or "")[:500]
    title = str(item.get("title") or "")[:120]
    author = str(item.get("author") or "")[:60]
    if not url:
        return None
    target_uid = "post:" + hashlib.sha1(url.encode("utf-8")).hexdigest()[:32]
    exists = db.scalar(
        select(OutreachAction.id).where(
            OutreachAction.workspace_id == account.workspace_id,
            OutreachAction.platform == account.platform,
            OutreachAction.target_uid == target_uid,
            OutreachAction.kind == consts.ACTION_KIND_COMMENT,
        ).limit(1)
    )
    if exists:
        return None
    text = entry.get("text") or ""
    action = OutreachAction(
        workspace_id=account.workspace_id,
        account_id=account.id,
        platform=account.platform,
        kind=consts.ACTION_KIND_COMMENT,
        origin=consts.ORIGIN_OUTREACH,
        target_uid=target_uid,
        target_name=author or None,
        target={"title": title, "author": author, "url": url, "reason": entry.get("reason") or ""},
        text=text,
        state=consts.ACTION_DRAFT,
        check_result=validate_text(text, platform=account.platform, kind=consts.ACTION_KIND_COMMENT),
        ai={"model": "judge", "units": 0},
    )
    db.add(action)
    db.flush()
    sync_action_activity(db, action, consts.ACTIVITY_PENDING)
    return action


def regenerate_browse_comment(db: Session, action: OutreachAction) -> None:
    """在同一条草稿上换一句。按 1 额度计。"""
    account = db.get(PlatformAccount, action.account_id)
    target = action.target or {}
    if account is None:
        raise AppError("账号不存在")
    aiquota.ensure(db, action.workspace_id, consts.AI_UNITS_JUDGE)
    item = {"ref": "1", "title": target.get("title") or "", "author": target.get("author") or "", "summary": target.get("title") or "", "kind": "post"}
    try:
        raw, usage = judge_feed(aiquota.llm_config(db), _brand(db, db.get(Workspace, action.workspace_id)), [], [item], ["comment"])
    except AiError as exc:
        raise AppError("AI 暂时不可用，请稍后再试", code="ai_unavailable") from exc
    aiquota.charge(db, action.workspace_id, consts.AI_UNITS_JUDGE, usage)
    text = next((entry.get("text") for entry in raw if entry.get("action") == "comment" and entry.get("text") and entry.get("text") != action.text), None)
    if not text:
        raise AppError("这次没想出更好的说法，换个时间再试", code="ai_bad_output")
    action.text = text
    action.edited = False
    action.check_result = validate_text(text, platform=action.platform, kind=action.kind)
    sync_action_activity(db, action, consts.ACTIVITY_PENDING)


def _in_window(routine: dict[str, Any], now: datetime) -> bool:
    current = counters.beijing(now)
    minute = current.hour * 60 + current.minute
    for window in routine["windows"]:
        if _parse_minutes(window["start"]) <= minute < _parse_minutes(window["end"]):
            return True
    return False


def job_mk_routine(db: Session, now: datetime | None = None) -> int:
    """日常互动：在商家设的时间段里，给开了日常互动的账号下发浏览任务。每天不超过 sessions_per_day 次。"""
    now = now or utcnow()
    count = 0
    day = counters.day_period(now)
    day_start = datetime.strptime(day, "%Y-%m-%d") - timedelta(hours=8)
    accounts = db.scalars(select(PlatformAccount).where(PlatformAccount.state == consts.ACCOUNT_ACTIVE).order_by(PlatformAccount.id)).all()
    for account in accounts:
        routine = routine_of(account)
        if not routine["enabled"] or not routine["windows"] or not _in_window(routine, now):
            continue
        if not active_subscription(db, account.workspace_id):
            continue
        runner = db.get(Runner, account.runner_id) if account.runner_id else None
        if not is_runner_online(runner):
            continue
        rows = db.execute(
            select(func.count(), func.max(Job.created_at)).where(Job.account_id == account.id, Job.kind == consts.KIND_BROWSE, Job.created_at >= day_start)
        ).one()
        started, last = int(rows[0] or 0), rows[1]
        if started >= int(routine["sessions_per_day"]):
            continue
        if last is not None and now - last < timedelta(minutes=SESSION_GAP_MINUTES):
            continue
        open_job = db.scalar(
            select(Job.id).where(Job.account_id == account.id, Job.kind == consts.KIND_BROWSE, Job.status.in_((consts.JOB_QUEUED, consts.JOB_LEASED))).limit(1)
        )
        if open_job:
            continue
        workspace = db.get(Workspace, account.workspace_id)
        if not check_and_record(db, account, "browse", now=now, workspace=workspace):
            continue
        minutes = min(int(routine["session_minutes"]), remaining(db, account, "browse", now))
        if minutes <= 0:
            continue
        grants = grants_of(db, account)
        budget = {action: (remaining(db, account, action, now) if grants.get(action, {}).get("enabled") else 0) for action in ENGAGE}
        enqueue(
            db,
            kind=consts.KIND_BROWSE,
            account=account,
            payload={"topics": routine["topics"], "minutes": minutes, "budget": budget},
            ref_type="account",
            ref_id=account.id,
            dedupe_key=f"routine:{account.id}:{day}:{started + 1}",
        )
        count += 1
    db.commit()
    return count
