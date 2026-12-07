"""会话、消息、未注册访谈和助手状态。"""

from __future__ import annotations

import secrets
import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..content.stats import team_stats
from ..core.crypto import sha256_hex
from ..core.db import new_session, utcnow
from ..core.errors import AppError, NotFound
from ..core.util import CN_TZ, iso
from ..models import CronLock, Workspace
from .consts import (
    CHECKLIST,
    GIFT_NONE,
    GIFT_POSTS,
    PHASE_INTERVIEW,
    ROLE_ASSISTANT,
    ROLE_USER,
    SESSION_GUEST,
    SESSION_MAIN,
    STATE_MESSAGES,
)
from .models import BrandProfile, ChatMessage, ChatSession, Topic, Workflow
from .profile import profile_out
from .workflow import workflow_out

# 会话锁最多占这么久：正常一轮对话几秒到几十秒，搭建团队最长一两分钟；进程中途崩了，到点自动让出
LOCK_TTL_SECONDS = 600
# 同一条对话上一轮还没结束时，后来的请求最多等这么久
LOCK_WAIT_SECONDS = 20.0


def _try_lock(name: str, owner: str, ttl: int) -> bool:
    """在 `cron_locks` 里占一行。用单独的短会话，占到就提交，不牵扯请求自己的事务。"""
    with new_session() as db:
        now = utcnow()
        expires = now + timedelta(seconds=ttl)
        taken = db.execute(update(CronLock).where(CronLock.name == name, CronLock.expires_at < now).values(owner=owner, expires_at=expires))
        if taken.rowcount == 1:
            db.commit()
            return True
        try:
            db.add(CronLock(name=name, owner=owner, expires_at=expires))
            db.commit()
            return True
        except IntegrityError:
            db.rollback()
            return False


def _unlock(name: str, owner: str) -> None:
    with new_session() as db:
        db.execute(delete(CronLock).where(CronLock.name == name, CronLock.owner == owner))
        db.commit()


@contextmanager
def session_lock(session_id: int, *, wait: float | None = None, ttl: int = LOCK_TTL_SECONDS) -> Iterator[None]:
    """同一条对话一次只处理一个请求。锁放在数据库里（`cron_locks` 表的一行），多进程部署、多台机器都互斥。

    上一轮还没结束时等一会儿；等不到抛 `session_busy`（409）。进到这里之前，调用方自己的数据库会话
    不能留着没提交的写入：SQLite 同一时刻只有一个写事务，占锁、放锁各要写一次库。
    """
    name = f"chat:{int(session_id)}"
    owner = secrets.token_hex(8)
    deadline = time.monotonic() + max(0.0, LOCK_WAIT_SECONDS if wait is None else wait)
    while not _try_lock(name, owner, ttl):
        if time.monotonic() >= deadline:
            raise AppError("上一句还在处理，等它回完再发", code="session_busy", status=409)
        time.sleep(0.2)
    try:
        yield
    finally:
        _unlock(name, owner)


def token_hash(token: str) -> str:
    return sha256_hex(token)


def message_out(message: ChatMessage) -> dict[str, Any]:
    """契约第 25.2 节的 Message。旧消息没有后四项，按空值输出。attachments 存的是发送时的 AssetRef。"""
    return {
        "id": message.id,
        "role": message.role,
        "text": message.text,
        "cards": message.cards or [],
        "attachments": message.attachments or [],
        "steps": message.steps or [],
        "suggestions": message.suggestions or [],
        "stopped": bool(message.stopped),
        "created_at": iso(message.created_at),
    }


def main_session(db: Session, workspace_id: int) -> ChatSession | None:
    return db.scalar(select(ChatSession).where(ChatSession.workspace_id == workspace_id, ChatSession.kind == SESSION_MAIN))


def _opening(db: Session, session: ChatSession) -> None:
    from ..ai import interview_opening

    db.add(ChatMessage(session_id=session.id, role=ROLE_ASSISTANT, text=interview_opening(), cards=[]))
    db.flush()


def ensure_main(db: Session, workspace_id: int) -> ChatSession:
    """确保每个工作区只有一条主会话并写入开场白。

    同一工作区第一次打开助手时可能同时来几个请求，都看到「还没有」：库里的部分唯一索引 uq_chat_main 只放进一条，
    后到的在保存点里插入失败，回滚这一小段后改用先建好的那条，不报错。
    """
    session = main_session(db, workspace_id)
    if session is not None:
        return session
    try:
        with db.begin_nested():
            session = ChatSession(workspace_id=workspace_id, kind=SESSION_MAIN, phase=PHASE_INTERVIEW, profile={})
            db.add(session)
            db.flush()
            _opening(db, session)
    except IntegrityError:
        session = main_session(db, workspace_id)
        if session is None:
            raise
    return session


def get_guest(db: Session, token: str, *, lock: bool = False) -> ChatSession:
    """按令牌找未注册会话。已经被认领的（令牌作废）也当不存在。"""
    query = select(ChatSession).where(ChatSession.token_hash == token_hash(token), ChatSession.kind == SESSION_GUEST)
    session = db.scalar(query.with_for_update() if lock else query)
    if session is None or session.claimed_at is not None:
        raise NotFound("访谈不存在")
    return session


def create_guest(db: Session, ip: str) -> tuple[str, ChatSession]:
    token = secrets.token_hex(16)
    session = ChatSession(
        kind=SESSION_GUEST,
        token_hash=token_hash(token),
        phase=PHASE_INTERVIEW,
        profile={},
        ip=(ip or "")[:45],
    )
    db.add(session)
    db.flush()
    _opening(db, session)
    return token, session


def guest_sessions_today(db: Session, now: datetime | None = None) -> int:
    """今天（北京时间）全站建了多少条未注册会话。认领之后会话不再是 guest，所以按创建时间和有没有访客 IP 来数。"""
    start, end = guest_day_bounds(now)
    return int(db.scalar(select(func.count()).select_from(ChatSession).where(ChatSession.ip.is_not(None), ChatSession.created_at >= start, ChatSession.created_at < end)) or 0)


def claim_guest(db: Session, workspace_id: int, token: str) -> tuple[bool, ChatSession]:
    """把未注册会话认领到工作区（契约第 15.3 节）。返回（是否认领了，工作区现在的主会话）。

    工作区已经有定位（主会话不在访谈阶段，或已经有用户消息）时不覆盖；令牌无论认没认领成都作废。
    认领 = 这条访谈变成工作区的主会话，消息和定位字段都带过来；原来那条只有开场白的主会话删掉。
    """
    # PostgreSQL 下两个认领请求会同时读到「未认领」：先锁工作区（同一工作区的认领排队，不会两边都删主会话），
    # 再锁这条访谈（先认领的把令牌作废后，后到的重新判断条件就查不到了，返回 404）。SQLite 忽略 FOR UPDATE。
    db.scalar(select(Workspace.id).where(Workspace.id == workspace_id).with_for_update())
    guest = get_guest(db, token, lock=True)
    main = main_session(db, workspace_id)
    now = utcnow()
    if main is not None and (main.phase != PHASE_INTERVIEW or user_message_count(db, main.id) > 0):
        # 不覆盖已有的定位；这条访谈用不上了，连同令牌一起删掉
        db.execute(delete(ChatMessage).where(ChatMessage.session_id == guest.id))
        db.delete(guest)
        db.flush()
        return False, main
    if main is not None:
        db.execute(delete(ChatMessage).where(ChatMessage.session_id == main.id))
        db.delete(main)
        # 先把旧的主会话删干净，再把访谈挂到工作区上（workspace_id 有唯一约束）
        db.flush()
    guest.workspace_id = workspace_id
    guest.kind = SESSION_MAIN
    guest.claimed_at = now
    guest.token_hash = None
    db.flush()
    return True, guest


def add_message(
    db: Session,
    session_id: int,
    role: str,
    text: str,
    cards: list | None = None,
    usage: dict | None = None,
    *,
    attachments: list | None = None,
    steps: list | None = None,
    suggestions: list | None = None,
    stopped: bool = False,
) -> ChatMessage:
    """落一条消息，并把这条对话的 updated_at 往后推（对话列表按它排序）。"""
    message = ChatMessage(
        session_id=session_id,
        role=role,
        text=text,
        cards=cards or [],
        usage=usage,
        attachments=attachments or None,
        steps=steps or None,
        suggestions=suggestions or None,
        stopped=bool(stopped),
    )
    db.add(message)
    db.execute(update(ChatSession).where(ChatSession.id == session_id).values(updated_at=utcnow()))
    db.flush()
    return message


def user_message_count(db: Session, session_id: int) -> int:
    return int(db.scalar(select(func.count()).select_from(ChatMessage).where(ChatMessage.session_id == session_id, ChatMessage.role == ROLE_USER)) or 0)


def history(db: Session, session_id: int, limit: int = 12) -> list[dict[str, str]]:
    rows = db.scalars(select(ChatMessage).where(ChatMessage.session_id == session_id).order_by(ChatMessage.id.desc()).limit(limit)).all()
    return [{"role": row.role, "text": row.text} for row in reversed(rows)]


def turns_before(db: Session, session_id: int, before_id: int | None, limit: int) -> list[dict[str, str]]:
    """这条对话里某条消息之前的最近几条（按时间先后），交给模型做上下文；条数只是读库的上限，字数预算由 AI 层再截。

    没有正文的助手消息（搭建进度、停下时还没写出字的）跳过；用户带过图的，在文字后面注一句带了几张图。
    """
    query = select(ChatMessage).where(ChatMessage.session_id == session_id)
    if before_id is not None:
        query = query.where(ChatMessage.id < before_id)
    rows = db.scalars(query.order_by(ChatMessage.id.desc()).limit(limit)).all()
    out: list[dict[str, str]] = []
    for row in reversed(rows):
        text = row.text or ""
        if row.role == ROLE_USER and row.attachments:
            videos = sum(1 for ref in row.attachments if isinstance(ref, dict) and ref.get("kind") == "video")
            pictures = len(row.attachments) - videos
            text = f"{text}（带了 {'、'.join(part for part in (f'{pictures} 张图' if pictures else '', f'{videos} 段视频' if videos else '') if part)}）"
        if text.strip():
            out.append({"role": row.role, "text": text})
    return out


def checklist(db: Session, workspace_id: int) -> dict[str, Any]:
    """启动清单（契约第 22.2、22.3 节）：五步的写法固定，完成与否按库里的真实记录算。"""
    profile = db.scalar(select(BrandProfile.id).where(BrandProfile.workspace_id == workspace_id))
    workflow = db.scalar(select(Workflow.id).where(Workflow.workspace_id == workspace_id))
    stats = team_stats(db, workspace_id)
    first = stats["first_published"]
    done = {
        "profile": profile is not None,
        "team": workflow is not None,
        # 至少一个可用的发布账号（第 22.1 节）：加了但没登录、被停用的不算
        "account": stats["accounts_ready"] > 0,
        "approve": stats["has_approved"],
        "publish": first is not None,
    }
    steps = [{"key": key, "label": label, "done": bool(done[key]), "cta_label": cta_label, "cta_path": cta_path} for key, label, cta_label, cta_path in CHECKLIST]
    return {"steps": steps, "done": sum(1 for item in steps if item["done"]), "total": len(steps), "first_published": first}


def gift_out(db: Session, workspace_id: int, workflow: Workflow | None) -> dict[str, Any]:
    from ..content.models import ContentItem

    ids = list(db.scalars(select(ContentItem.id).where(ContentItem.workspace_id == workspace_id, ContentItem.origin == "gift").order_by(ContentItem.id).limit(GIFT_POSTS)).all())
    topics = db.scalar(select(func.count()).select_from(Topic).where(Topic.workspace_id == workspace_id))
    return {"state": workflow.gift_state if workflow else GIFT_NONE, "content_ids": ids, "topic_count": int(topics or 0)}


def assistant_state(db: Session, session: ChatSession, workspace_id: int | None = None) -> dict[str, Any]:
    """构造助手状态，所有数字都来自数据库。"""
    workspace_id = workspace_id or session.workspace_id
    profile = db.scalar(select(BrandProfile).where(BrandProfile.workspace_id == workspace_id)) if workspace_id else None
    workflow = db.scalar(select(Workflow).where(Workflow.workspace_id == workspace_id)) if workspace_id else None
    messages = db.scalars(select(ChatMessage).where(ChatMessage.session_id == session.id).order_by(ChatMessage.id.desc()).limit(STATE_MESSAGES)).all()
    return {
        "session_id": session.id,
        "phase": session.phase,
        "messages": [message_out(message) for message in reversed(messages)],
        "profile": profile_out(profile, session if profile is None else None),
        "workflow": workflow_out(db, workflow) if workflow else None,
        "checklist": checklist(db, workspace_id) if workspace_id else None,
        "gift": gift_out(db, workspace_id, workflow) if workspace_id else None,
    }


def guest_day_bounds(now: datetime | None = None) -> tuple[datetime, datetime]:
    """返回北京时间今天对应的 UTC 数据库边界。"""
    current = now or datetime.now(CN_TZ)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc).astimezone(CN_TZ)
    start_local = current.astimezone(CN_TZ).replace(hour=0, minute=0, second=0, microsecond=0)
    end_local = start_local + timedelta(days=1)
    return start_local.astimezone(timezone.utc).replace(tzinfo=None), end_local.astimezone(timezone.utc).replace(tzinfo=None)


def cleanup_guests(db: Session, now: datetime | None = None) -> int:
    """删除七天未认领的未注册会话和消息。"""
    cutoff = (now or utcnow()) - timedelta(days=7)
    ids = db.scalars(select(ChatSession.id).where(ChatSession.kind == SESSION_GUEST, ChatSession.claimed_at.is_(None), ChatSession.updated_at < cutoff)).all()
    if not ids:
        return 0
    db.execute(delete(ChatMessage).where(ChatMessage.session_id.in_(ids)))
    count = db.execute(delete(ChatSession).where(ChatSession.id.in_(ids))).rowcount
    db.commit()
    return int(count or 0)
