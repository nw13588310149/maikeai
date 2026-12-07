"""自动回复别人在我作品下的评论（Conversation 的评论那一半）。

商家在账号授权里打开「回复评论」并勾上「也回复我作品下的评论」后：
`mk_inbox` 每隔 INBOX_INTERVAL_MIN 分钟、在活跃时段里给账号下发一次 sync_inbox，读通知里的新评论；
结果按「一条评论一个会话」存进 conversations / conversation_messages，同一条评论只收一次；
`mk_inbox_reply` 给还没回的会话让 AI 以作者的身份起草一句回复，检查通过且账号是「直接发」就进待发送，
由 `mk_dispatch` 照常下发（不看每日上限，间隔、活跃时段照旧；平台风控时整个账号停下，见 results）。
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..ai import AiError, ChatTurn, risk_words_for, suggest_reply
from ..core import site
from ..core.db import utcnow
from ..core.errors import AppError
from ..core.util import iso
from ..models import Workspace
from . import aiquota, blacklist, consts, platforms
from .drafting import check_action_text
from .grants import sync_action_activity
from .limits import active_now
from .models import Conversation, ConversationMessage, Job, OutreachAction, PlatformAccount, Product, Runner
from .phase2_service import active_subscription, product_brief
from .queue import enqueue
from .utils import inbox_wanted, is_runner_online

KIND_COMMENT = "comment"
# 一轮最多给几个会话起草，模型出错的会话隔这么久再试
DRAFT_BATCH = 10
DRAFT_RETRY_MIN = 10
# 起草时带上同一个人在同一条作品下最近几句来回
HISTORY_TURNS = 6
REPLY_INSTRUCTION = (
    "你是这条作品的作者，正在回复别人在你作品下的评论。先认真回应对方说的具体内容："
    "是问题就直接给能照着做的答案，是夸奖就真诚道谢，是吐槽就平和接住。"
    "只有对方的话和产品档案里说的需求有关时，才顺带提一句产品、请对方看主页的说明；其余时候不提产品。"
    "不确定的不要编，不对账号安全做保证，不留站外联系方式和链接。"
)


def _accounts(db: Session) -> list[PlatformAccount]:
    rows = db.scalars(select(PlatformAccount).where(PlatformAccount.state == consts.ACCOUNT_ACTIVE).order_by(PlatformAccount.id)).all()
    return [
        account for account in rows
        if inbox_wanted(account)
        and platforms.has_capability(db, account.platform, "inbox")
        and platforms.has_capability(db, account.platform, "reply")
    ]


def job_mk_inbox(db: Session, now: datetime | None = None) -> int:
    """给打开了自动回复作品评论的账号下发读通知的任务。上一轮还没结束、离上一轮不够久、不在活跃时段的不派。"""
    now = now or utcnow()
    count = 0
    for account in _accounts(db):
        workspace = db.get(Workspace, account.workspace_id)
        if workspace is None or workspace.automation_paused_at is not None or not active_subscription(db, account.workspace_id):
            continue
        if not active_now(workspace.settings, now):
            continue
        if not is_runner_online(db.get(Runner, account.runner_id) if account.runner_id else None):
            continue
        last = db.scalar(
            select(Job).where(Job.account_id == account.id, Job.kind == consts.KIND_SYNC_INBOX).order_by(Job.id.desc()).limit(1)
        )
        if last is not None and (
            last.status in (consts.JOB_QUEUED, consts.JOB_LEASED)
            or last.created_at > now - timedelta(minutes=consts.INBOX_INTERVAL_MIN)
        ):
            continue
        try:
            enqueue(
                db,
                kind=consts.KIND_SYNC_INBOX,
                account=account,
                payload={"since": iso(_since(db, account, now)), "kinds": [KIND_COMMENT]},
                ref_type="account",
                ref_id=account.id,
                dedupe_key=f"inbox:{account.id}:{now:%Y%m%d%H%M}",
            )
        except AppError:
            continue
        count += 1
    db.commit()
    return count


def _since(db: Session, account: PlatformAccount, now: datetime) -> datetime:
    """从上一次读成功的时候往前重叠一段开始读；从没读过就往回看一天。"""
    done = db.scalar(
        select(Job).where(
            Job.account_id == account.id,
            Job.kind == consts.KIND_SYNC_INBOX,
            Job.status == consts.JOB_DONE,
        ).order_by(Job.id.desc()).limit(1)
    )
    if done is not None:
        return (done.leased_at or done.created_at) - timedelta(minutes=consts.INBOX_OVERLAP_MIN)
    return now - timedelta(hours=consts.INBOX_FIRST_LOOKBACK_HOURS)


def handle_sync_inbox(db: Session, job: Job, result: dict[str, Any]) -> None:
    """通知里读回来的评论入库。自己的号发的、没有作品地址的跳过；同一条评论只收一次，新收的记一条未读。"""
    account = db.get(PlatformAccount, job.account_id) if job.account_id else None
    if account is None or account.state == consts.ACCOUNT_REMOVED:
        return
    own = {
        uid
        for uid in db.scalars(
            select(PlatformAccount.platform_uid).where(
                PlatformAccount.workspace_id == account.workspace_id,
                PlatformAccount.platform == account.platform,
                PlatformAccount.state != consts.ACCOUNT_REMOVED,
            )
        ).all()
        if uid
    }
    for raw in result.get("threads") or []:
        if not isinstance(raw, dict) or raw.get("kind") != KIND_COMMENT:
            continue
        item = raw.get("item") if isinstance(raw.get("item"), dict) else {}
        peer = raw.get("peer") if isinstance(raw.get("peer"), dict) else {}
        thread_id = str(raw.get("platform_thread_id") or "")[:160]
        uid = str(peer.get("platform_uid") or "")[:80]
        url = str(item.get("url") or "")[:500]
        if not thread_id or not uid or uid in own or not url.startswith(("https://", "http://")):
            continue
        conv = db.scalar(
            select(Conversation).where(
                Conversation.account_id == account.id,
                Conversation.kind == KIND_COMMENT,
                Conversation.platform_thread_id == thread_id,
            )
        )
        if conv is None:
            conv = Conversation(
                workspace_id=account.workspace_id,
                account_id=account.id,
                platform=account.platform,
                kind=KIND_COMMENT,
                platform_thread_id=thread_id,
                peer_uid=uid,
                peer_name=str(peer.get("nickname") or "")[:80] or None,
                peer_avatar=str(peer.get("avatar_url") or "")[:500] or None,
                item_title=str(item.get("title") or "")[:300] or None,
                item_url=url,
                unread=0,
                status="open",
            )
            db.add(conv)
            db.flush()
        for msg in raw.get("messages") or []:
            if not isinstance(msg, dict):
                continue
            msg_id = str(msg.get("platform_msg_id") or "")[:160]
            text = str(msg.get("text") or "").strip()
            if not msg_id or len(text) < 2:
                continue
            exists = db.scalar(
                select(ConversationMessage.id).where(
                    ConversationMessage.conversation_id == conv.id,
                    ConversationMessage.platform_msg_id == msg_id,
                )
            )
            if exists:
                continue
            sent_at = _parse_time(msg.get("sent_at"))
            db.add(
                ConversationMessage(
                    conversation_id=conv.id,
                    workspace_id=account.workspace_id,
                    direction="in",
                    text=text,
                    platform_msg_id=msg_id,
                    sent_at=sent_at,
                )
            )
            conv.unread = int(conv.unread or 0) + 1
            conv.last_message_at = sent_at or utcnow()
            conv.last_message_preview = text[:200]
        db.flush()


def job_mk_inbox_reply(db: Session, now: datetime | None = None) -> int:
    """给有未读评论的会话起草回复。账号是「直接发」且检查通过就直接进待发送，否则留在「等你确认」。"""
    now = now or utcnow()
    count = 0
    rows = db.scalars(
        select(Conversation).where(
            Conversation.kind == KIND_COMMENT,
            Conversation.status == "open",
            Conversation.unread > 0,
        ).order_by(Conversation.id).limit(DRAFT_BATCH * 3)
    ).all()
    for conv in rows:
        if count >= DRAFT_BATCH:
            break
        if conv.ai_suggested_at is not None and conv.ai_suggested_at > now - timedelta(minutes=DRAFT_RETRY_MIN):
            continue
        account = db.get(PlatformAccount, conv.account_id)
        if account is None or account.state != consts.ACCOUNT_ACTIVE or not inbox_wanted(account):
            continue
        if not active_subscription(db, conv.workspace_id):
            continue
        last = db.scalar(
            select(ConversationMessage).where(
                ConversationMessage.conversation_id == conv.id,
                ConversationMessage.direction == "in",
            ).order_by(ConversationMessage.id.desc()).limit(1)
        )
        if last is None:
            conv.unread = 0
            continue
        if blacklist.matches(db, conv.workspace_id, conv.platform, platform_uid=conv.peer_uid, nickname=conv.peer_name, content=last.text):
            conv.unread = 0
            conv.status = "closed"
            continue
        try:
            _draft(db, account, conv, last, now)
        except AppError:
            conv.ai_suggested_at = now
            continue
        count += 1
    db.commit()
    return count


def _draft(db: Session, account: PlatformAccount, conv: Conversation, last: ConversationMessage, now: datetime) -> OutreachAction:
    product = db.scalar(
        select(Product).where(Product.workspace_id == conv.workspace_id, Product.archived.is_(False)).order_by(Product.id).limit(1)
    )
    if product is None:
        raise AppError("还没有产品档案", code="no_product")
    kind = consts.ACTION_KIND_REPLY
    aiquota.ensure(db, conv.workspace_id, consts.AI_UNITS_REPLY, now)
    try:
        draft = suggest_reply(
            aiquota.llm_config(db),
            product_brief(product),
            platform=conv.platform,
            kind=kind,
            history=_history(db, conv),
            risk=risk_words_for(site.get(db, "risk_words"), conv.platform, kind),
            workflow_instruction=REPLY_INSTRUCTION,
            item_title=conv.item_title or "",
        )
    except AiError as exc:
        raise AppError(str(exc), code=getattr(exc, "code", "ai_error")) from exc
    aiquota.charge(db, conv.workspace_id, consts.AI_UNITS_REPLY, draft.usage, now)
    check = check_action_text(db, workspace_id=conv.workspace_id, product_id=product.id, platform=conv.platform, kind=kind, text=draft.text)
    state = consts.ACTION_APPROVED if account.mode == consts.MODE_AUTO and check["ok"] else consts.ACTION_DRAFT
    action = OutreachAction(
        workspace_id=conv.workspace_id,
        conversation_id=conv.id,
        account_id=account.id,
        platform=conv.platform,
        kind=kind,
        origin=consts.ORIGIN_FOLLOWUP,
        target_uid=conv.peer_uid or "",
        target_name=conv.peer_name,
        target={
            "kind": "comment",
            "title": (conv.item_title or "")[:120],
            "author": conv.peer_name or "",
            "url": conv.item_url or "",
            "item_id": _note_id(conv.item_url or ""),
            "comment_id": last.platform_msg_id,
            "comment": last.text[:300],
            "reason": "别人在你的作品下评论",
        },
        text=draft.text,
        state=state,
        check_result=check,
        ai={"model": draft.model, "units": consts.AI_UNITS_REPLY},
        approved_at=now if state == consts.ACTION_APPROVED else None,
    )
    db.add(action)
    conv.unread = 0
    conv.ai_suggestion = draft.text
    conv.ai_suggested_at = now
    db.flush()
    if state == consts.ACTION_DRAFT:
        sync_action_activity(db, action, consts.ACTIVITY_PENDING)
    return action


def _history(db: Session, conv: Conversation) -> list[ChatTurn]:
    """同一个人在同一条作品下最近的几句来回（含我方发出去的），按时间排。"""
    ids = db.scalars(
        select(Conversation.id).where(
            Conversation.account_id == conv.account_id,
            Conversation.kind == KIND_COMMENT,
            Conversation.peer_uid == conv.peer_uid,
            Conversation.item_url == conv.item_url,
        )
    ).all()
    rows = db.scalars(
        select(ConversationMessage).where(ConversationMessage.conversation_id.in_(ids)).order_by(ConversationMessage.id.desc()).limit(HISTORY_TURNS)
    ).all()
    return [ChatTurn(role="peer" if row.direction == "in" else "me", text=row.text) for row in reversed(rows)]


def after_send(db: Session, action: OutreachAction) -> None:
    """回复发出去了（或结果不确定）：记进会话，下次起草时 AI 知道自己说过什么。"""
    if not action.conversation_id or action.state not in (consts.ACTION_SENT, consts.ACTION_UNCERTAIN):
        return
    msg_id = f"action:{action.id}"
    exists = db.scalar(
        select(ConversationMessage.id).where(
            ConversationMessage.conversation_id == action.conversation_id,
            ConversationMessage.platform_msg_id == msg_id,
        )
    )
    if exists:
        return
    db.add(
        ConversationMessage(
            conversation_id=action.conversation_id,
            workspace_id=action.workspace_id,
            direction="out",
            text=action.text,
            platform_msg_id=msg_id,
            sent_at=action.sent_at or utcnow(),
            action_id=action.id,
        )
    )


def _note_id(url: str) -> str:
    path = url.split("?", 1)[0].rstrip("/")
    return path.rsplit("/", 1)[-1] if "/explore/" in path or "/discovery/item/" in path else ""


def _parse_time(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        moment = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    if moment.tzinfo is not None:
        moment = moment.astimezone(timezone.utc).replace(tzinfo=None)
    return moment
