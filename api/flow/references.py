"""策划用的参考笔记：每天按参考词搜一遍、把参考账号的近期作品看一遍，热门的交给选题 AI 参考。

读回来的笔记只留在任务结果里（results.handle_search 遇到 ref_type="refs" 直接返回，不入库、不取评论），
任务表按期清理，所以这里只看最近 REF_LOOKBACK_DAYS 天的结果。
读笔记用工作区里登了网页版的同平台账号，优先用运营号；不在账号的活跃时段、执行端不在线时不派。
"""

from __future__ import annotations

import hashlib
import logging
import re
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..core.db import utcnow
from ..core.errors import AppError
from ..mk import consts as mk_consts
from ..mk import platforms
from ..mk.limits import active_now
from ..mk.models import Job, PlatformAccount, Runner
from ..mk.queue import enqueue
from ..mk.utils import is_runner_online, surfaces_of
from .models import Topic, Workflow
from .topics import today_beijing
from .workflow import normalize, stage_map

log = logging.getLogger("flow.references")

REF_TYPE = "refs"
SEARCH_LIMIT = 20
POSTS_LIMIT = 10
REF_LOOKBACK_DAYS = 7
REF_TOP = 15
_USED_RE = re.compile(r"参考：《(.+?)》")


def _readers(db: Session, workspace_id: int) -> dict[str, list[PlatformAccount]]:
    rows = db.scalars(
        select(PlatformAccount).where(PlatformAccount.workspace_id == workspace_id, PlatformAccount.state == mk_consts.ACCOUNT_ACTIVE).order_by(PlatformAccount.id)
    ).all()
    out: dict[str, list[PlatformAccount]] = {}
    for account in rows:
        if "web" not in surfaces_of(account):
            continue
        if not is_runner_online(db.get(Runner, account.runner_id) if account.runner_id else None):
            continue
        out.setdefault(account.platform, []).append(account)
    for accounts in out.values():
        accounts.sort(key=lambda row: (row.purpose not in (mk_consts.PURPOSE_PUBLISH, mk_consts.PURPOSE_BOTH), row.id))
    return out


def _publish_platforms(db: Session, workspace_id: int, publish: dict[str, Any]) -> list[str]:
    ids = list(publish.get("account_ids") or [])
    query = select(PlatformAccount.platform).where(PlatformAccount.workspace_id == workspace_id, PlatformAccount.state == mk_consts.ACCOUNT_ACTIVE)
    if ids:
        query = query.where(PlatformAccount.id.in_(ids))
    else:
        query = query.where(PlatformAccount.purpose.in_((mk_consts.PURPOSE_PUBLISH, mk_consts.PURPOSE_BOTH)))
    return sorted(set(db.scalars(query).all()))


def _key(workspace_id: int, day: str, kind: str, value: str) -> str:
    return f"refs:{workspace_id}:{day}:{kind}:{hashlib.sha1(value.encode()).hexdigest()[:12]}"


def schedule(db: Session, workflow: Workflow, workspace: Any, now: datetime) -> int:
    """给一个工作区排今天的参考笔记任务；今天已经排过的词和账号不再排。返回新排的任务数。"""
    stages = stage_map(normalize(workflow.definition))
    plan = stages["plan"]
    keywords: list[str] = list(plan.get("ref_keywords") or [])
    accounts: list[dict[str, str]] = list(plan.get("ref_accounts") or [])
    if not keywords and not accounts:
        return 0
    readers = _readers(db, workspace.id)
    day = today_beijing(now).isoformat()
    jobs: list[tuple[str, PlatformAccount, dict[str, Any], str]] = []
    for platform in _publish_platforms(db, workspace.id, stages["publish"]):
        pool = [row for row in readers.get(platform, []) if active_now(workspace.settings, now)]
        if pool and platforms.has_capability(db, platform, mk_consts.KIND_SEARCH):
            for keyword in keywords:
                jobs.append((mk_consts.KIND_SEARCH, pool[0], {"keyword": keyword, "limit": SEARCH_LIMIT, "sort": "general"}, _key(workspace.id, day, platform, keyword)))
    for target in accounts:
        pool = readers.get(target["platform"], [])
        if pool and platforms.has_capability(db, target["platform"], mk_consts.KIND_USER_POSTS) and active_now(workspace.settings, now):
            jobs.append((mk_consts.KIND_USER_POSTS, pool[0], {"url": target["url"], "name": target.get("name") or "", "limit": POSTS_LIMIT}, _key(workspace.id, day, "u", target["url"])))
    count = 0
    for kind, account, payload, key in jobs:
        if db.scalar(select(Job.id).where(Job.dedupe_key == key)):
            continue
        try:
            with db.begin_nested():
                enqueue(db, kind=kind, account=account, payload=payload, ref_type=REF_TYPE, ref_id=workspace.id, run_after=now, dedupe_key=key)
            count += 1
        except (IntegrityError, AppError) as exc:
            log.info("参考笔记任务没排上（工作区 %s）：%s", workspace.id, exc)
    return count


def collect(db: Session, workspace_id: int, now: datetime | None = None, top: int = REF_TOP) -> list[dict[str, Any]]:
    """最近几天读回来的参考笔记：去重、去掉自己账号的和已经参考过的，按点赞从高到低取前 top 条。"""
    now = now or utcnow()
    rows = db.scalars(
        select(Job)
        .where(Job.ref_type == REF_TYPE, Job.ref_id == workspace_id, Job.status == mk_consts.JOB_DONE, Job.created_at >= now - timedelta(days=REF_LOOKBACK_DAYS))
        .order_by(Job.id.desc())
        .limit(200)
    ).all()
    own = {uid for uid in db.scalars(select(PlatformAccount.platform_uid).where(PlatformAccount.workspace_id == workspace_id)).all() if uid}
    used: set[str] = set()
    for angle in db.scalars(select(Topic.angle).where(Topic.workspace_id == workspace_id).order_by(Topic.id.desc()).limit(100)).all():
        used.update(_USED_RE.findall(angle or ""))
    seen: set[str] = set()
    out: list[dict[str, Any]] = []
    for job in rows:
        for raw in (job.result or {}).get("items") or []:
            if not isinstance(raw, dict):
                continue
            item_id = str(raw.get("platform_item_id") or "")
            title = str(raw.get("title") or "").strip()
            if not item_id or not title or item_id in seen or title in used or str(raw.get("author_uid") or "") in own:
                continue
            seen.add(item_id)
            out.append({
                "id": item_id,
                "title": title[:60],
                "desc": str(raw.get("content") or "").strip()[:200],
                "likes": _int(raw.get("like_count")),
                "author": str(raw.get("author_name") or "")[:30],
                "url": str(raw.get("url") or ""),
            })
    out.sort(key=lambda item: item["likes"], reverse=True)
    return out[:top]


def _int(value: Any) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def used_marker(reference: dict[str, Any]) -> str:
    return f"参考：《{reference['title']}》"
