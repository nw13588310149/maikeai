"""执行端任务结果处理注册表。"""

from __future__ import annotations

import random
from collections.abc import Callable
from datetime import timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import notify
from ..core.crypto import encrypt_json
from ..core.db import utcnow
from . import consts, inbox, nurture, platforms
from .human_errors import human_error
from .grants import add_activity, routine_stop, sync_action_activity
from .models import Artifact, BrowseSession, Campaign, Item, Job, Lead, OutreachAction, PlatformAccount, SelectorConfig
from .phase2_service import add_usage
from .queue import cancel_queued
from .utils import inbox_wanted, owner_id_of

Handler = Callable[[Session, Job, dict[str, Any]], None]
HANDLERS: dict[str, Handler] = {}


def register(kind: str) -> Callable[[Handler], Handler]:
    """注册某种任务的结果处理函数。"""
    def deco(fn: Handler) -> Handler:
        HANDLERS[kind] = fn
        return fn

    return deco


def process_result(
    db: Session,
    job: Job,
    *,
    status: str,
    result: dict[str, Any],
    error_code: str | None,
    error: str | None,
    artifact_ids: list[int] | None = None,
) -> None:
    """处理执行端上报结果，写终态并同步账号状态。"""
    now = utcnow()
    job.result = result
    job.error_code = error_code
    job.error = error
    job.progress = None
    job._artifact_ids = list(artifact_ids or [])    # 只在这次处理里用，不入库
    if job.kind == consts.KIND_LOGIN and status != consts.JOB_DONE:
        _mark_login_failed(db, job, error or "登录未成功，请重新登录")
    if _handle_common_error(db, job, error_code, error):
        job.status = consts.JOB_FAILED
        job.finished_at = now
        # 浏览中途出错：已经做了的照常落记录（契约第 28.6 节）
        if job.kind == consts.KIND_BROWSE:
            handle_browse(db, job, result)
        _nurture_visit_failed(db, job)
        _follow_benchmark(db, job)
        return
    if _retry_read_job(job, error_code, now):
        return
    # 先写终态再调处理器：处理器以上报的外层 status 为准（契约第 12.9、18 节），读到的不能还是 leased
    job.status = status
    job.finished_at = now
    handler = HANDLERS.get(job.kind)
    if handler and (status == consts.JOB_DONE or job.kind in consts.WRITE_KINDS or job.kind == consts.KIND_BROWSE):
        handler(db, job, result)
    if status != consts.JOB_DONE:
        _nurture_visit_failed(db, job)
    _follow_benchmark(db, job)


def _follow_benchmark(db: Session, job: Job) -> None:
    """对标账号这一轮看完了，就按商家定位去全网搜。养号进主页用的也是 user_posts，不在这里。"""
    if job.kind != consts.KIND_USER_POSTS or job.ref_type != "campaign":
        return
    from .discover import follow_benchmark

    follow_benchmark(db, job)


def _nurture_visit_failed(db: Session, job: Job) -> None:
    """养号进主页的任务没成：线索不能一直停在「正在进主页」（契约第 30.2 节）。"""
    if job.kind == consts.KIND_USER_POSTS and job.ref_type == "lead":
        nurture.visit_failed(db, job)


def _handle_common_error(db: Session, job: Job, error_code: str | None, error: str | None) -> bool:
    if not error_code:
        return False
    account = db.get(PlatformAccount, job.account_id) if job.account_id else None
    if account and account.state == consts.ACCOUNT_REMOVED:
        return False
    if error_code in consts.RISK_ERRORS and account:
        routine_stop(account)
        account.state = consts.ACCOUNT_RISK_PAUSED
        account.risk_code = error_code
        account.risk_at = utcnow()
        account.status_note = human_error(error_code, error, fallback="账号触发平台提醒，已先暂停")[:200]
        _notify_account(db, account, "账号已暂停", account.status_note, f"risk:{account.id}:{error_code}:{utcnow():%Y%m%d}")
        cancel_queued(db, account_id=account.id, write_only=True)
        # 碰到验证码、频繁就停：排着的搜索、读评论也不再跑，恢复后下一轮扫描会重新派
        cancel_queued(db, account_id=account.id, kinds=(consts.KIND_SEARCH, consts.KIND_FETCH_COMMENTS))
        return job.kind not in consts.WRITE_KINDS
    if error_code == consts.ERR_NEED_LOGIN and account:
        from datetime import timedelta

        # 刚被平台暂停、紧跟着又报登录失效：是同一次事故，暂停那条站内信已经叫人去处理了，不再追发一条
        same_incident = account.risk_at is not None and utcnow() - account.risk_at < timedelta(minutes=SAME_INCIDENT_MINUTES)
        routine_stop(account)
        account.state = consts.ACCOUNT_NEED_LOGIN
        account.status_note = human_error(error_code, error, fallback="登录已过期，请重新扫码登录")[:200]
        if not same_incident:
            _notify_account(db, account, "账号需要重新登录", account.status_note, f"need-login:{account.id}:{utcnow():%Y%m%d}")
        cancel_queued(db, account_id=account.id, write_only=True)
        return job.kind not in consts.WRITE_KINDS
    if error_code == consts.ERR_SELECTOR_BROKEN:
        key = str((job.result or {}).get("key") or (job.payload or {}).get("key") or job.kind)
        platform = account.platform if account else "unknown"
        notify.notify_staff(
            db,
            "执行端选择器失效",
            f"{platform} 的 {key} 选择器疑似失效：{error or ''}",
            None,
            f"selector:{platform}:{key}:{utcnow():%Y%m%d}",
        )
    return False


def _retry_read_job(job: Job, error_code: str | None, now) -> bool:
    if job.kind not in consts.READ_KINDS or error_code not in consts.RETRYABLE_ERRORS:
        return False
    if int(job.attempts or 0) >= int(job.max_attempts or 1):
        return False
    job.status = consts.JOB_QUEUED
    job.run_after = now + timedelta(seconds=random.randint(30, 90))
    job.lease_token = None
    job.leased_at = None
    job.lease_expires_at = None
    return True


_PLATFORM_NAMES = {"xhs": "小红书", "douyin": "抖音"}
# 刚被平台暂停后这么多分钟内又报登录失效，算同一次事故，不再单独发一条站内信
SAME_INCIDENT_MINUTES = 10


def account_title(account: PlatformAccount, title: str) -> str:
    """站内信标题里写明是哪个账号：两个号前后脚出事时，光写「账号已风控暂停」分不清是谁。"""
    name = (account.nickname or account.label or "").strip()
    platform = _PLATFORM_NAMES.get(account.platform, account.platform or "")
    who = f"{platform}「{name}」" if name else f"{platform}账号"
    return f"{title}：{who}"


def _notify_account(db: Session, account: PlatformAccount, title: str, body: str, dedupe_key: str) -> None:
    user_id = owner_id_of(db, account.workspace_id)
    if user_id:
        notify.send(db, user_id, "marketing", account_title(account, title), body, "/accounts", dedupe_key)


def _mark_login_failed(db: Session, job: Job, message: str) -> None:
    account = db.get(PlatformAccount, job.account_id) if job.account_id else None
    if not account or account.state == consts.ACCOUNT_REMOVED:
        return
    routine_stop(account)
    account.state = consts.ACCOUNT_NEED_LOGIN
    account.status_note = message


def _save_profile_url(account: PlatformAccount, profile: dict[str, Any]) -> None:
    extra = profile.get("extra") if isinstance(profile.get("extra"), dict) else {}
    url = str(extra.get("profile_url") or "").strip()
    if url.startswith(("https://", "http://")):
        account.profile_url = url[:500]


@register(consts.KIND_LOGIN)
def handle_login(db: Session, job: Job, result: dict[str, Any]) -> None:
    """登录成功后激活账号并保存资料。"""
    account = db.get(PlatformAccount, job.account_id)
    if not account or account.state == consts.ACCOUNT_REMOVED:
        return
    profile = result.get("profile") or {}
    uid = str(profile.get("platform_uid") or "").strip()
    if uid:
        duplicate = db.scalar(
            select(PlatformAccount).where(
                PlatformAccount.workspace_id == account.workspace_id,
                PlatformAccount.platform == account.platform,
                PlatformAccount.platform_uid == uid,
                PlatformAccount.id != account.id,
                PlatformAccount.state != consts.ACCOUNT_REMOVED,
            )
        )
        if duplicate:
            account.state = consts.ACCOUNT_NEED_LOGIN
            account.status_note = "这个平台账号已经添加过了"
            return
    account.platform_uid = uid or account.platform_uid
    account.nickname = (profile.get("nickname") or account.nickname or "")[:80] or None
    account.avatar_url = (profile.get("avatar_url") or account.avatar_url or "")[:500] or None
    _save_profile_url(account, profile)
    account.state = consts.ACCOUNT_ACTIVE
    account.status_note = None
    account.risk_code = None
    # risk_at 不清：它是「最近一次被平台拦」的时间，重新登录以后的减量期要靠它算（契约第 32 节）
    account.session_at = utcnow()
    if account.warmup_from is None:
        account.warmup_from = utcnow()
    if account.runtime == consts.RUNTIME_CLOUD and result.get("storage_state") is not None:
        account.session_enc = encrypt_json(result["storage_state"], aad=f"acct:{account.id}")
    from ..flow.engage import resync

    db.flush()
    resync(db, account.workspace_id)


@register(consts.KIND_CHECK_SESSION)
def handle_check_session(db: Session, job: Job, result: dict[str, Any]) -> None:
    """会话检查成功时刷新账号状态。"""
    account = db.get(PlatformAccount, job.account_id)
    if not account or account.state == consts.ACCOUNT_REMOVED:
        return
    account.last_check_at = utcnow()
    if result.get("logged_in"):
        profile = result.get("profile") or {}
        if account.state in (consts.ACCOUNT_NEW, consts.ACCOUNT_LOGIN_PENDING, consts.ACCOUNT_NEED_LOGIN, consts.ACCOUNT_ACTIVE):
            account.state = consts.ACCOUNT_ACTIVE
            account.status_note = None
        else:
            return
        if profile.get("platform_uid"):
            account.platform_uid = str(profile["platform_uid"])[:80]
        if profile.get("nickname"):
            account.nickname = str(profile["nickname"])[:80]
        if profile.get("avatar_url"):
            account.avatar_url = str(profile["avatar_url"])[:500]
        _save_profile_url(account, profile)
        if account.warmup_from is None:
            account.warmup_from = utcnow()
        surfaces = (profile.get("extra") or {}).get("surfaces") if isinstance(profile.get("extra"), dict) else None
        if inbox_wanted(account) and isinstance(surfaces, dict) and surfaces.get("web") is False:
            # 创作面还登着，但自动回复作品评论要用的网页版没登：提示重新登录，扫网页版的码
            routine_stop(account)
            account.state = consts.ACCOUNT_NEED_LOGIN
            account.status_note = "自动回复作品下的评论要用网页版，网页版还没登录，请重新登录并扫网页版的码"
            _notify_account(db, account, "账号需要登录网页版", account.status_note, f"need-web:{account.id}:{utcnow():%Y%m%d}")
    else:
        routine_stop(account)
        account.state = consts.ACCOUNT_NEED_LOGIN
        account.status_note = "登录已失效，请重新登录"
        _notify_account(db, account, "账号需要重新登录", account.status_note, f"need-login:{account.id}:{utcnow():%Y%m%d}")
        cancel_queued(db, account_id=account.id, write_only=True)


def selector_versions(db: Session) -> dict[str, int]:
    """返回各平台已启用选择器的最大版本。"""
    out: dict[str, int] = {}
    rows = db.execute(
        select(SelectorConfig.platform, SelectorConfig.version).where(SelectorConfig.enabled.is_(True))
    ).all()
    for platform, version in rows:
        out[platform] = max(out.get(platform, 0), int(version))
    return out


def _source_label(job: Job) -> str | None:
    payload = job.payload or {}
    if job.kind == consts.KIND_USER_POSTS:
        return ("对标：" + str(payload.get("name") or "对标账号"))[:60]
    return payload.get("keyword")


@register(consts.KIND_SEARCH)
@register(consts.KIND_USER_POSTS)
def handle_search(db: Session, job: Job, result: dict[str, Any]) -> None:
    """搜索结果、对标账号的作品入库，并为内容下发取评论任务。对标来的内容 keyword 记「对标：备注名」。"""
    from .queue import enqueue

    # 养号进别人主页用的也是这个任务：读回来的作品不入库，直接安排点赞、评论（契约第 30.2 节）
    if job.ref_type == "lead":
        nurture.after_visit(db, job, result)
        return
    # 策划用的参考笔记只留在任务结果里，不入库、不取评论（api/flow/references.py）
    if job.ref_type == "refs":
        return
    account = db.get(PlatformAccount, job.account_id)
    if not account:
        return
    campaign_id = int((job.payload or {}).get("campaign_id") or 0)
    campaign = db.get(Campaign, campaign_id) if campaign_id else None
    limit = 50 if campaign is None or campaign.max_comments is None else int(campaign.max_comments) or consts.COMMENTS_ALL_LIMIT
    max_age_days = 30 if campaign is None or campaign.comment_max_age_days is None else int(campaign.comment_max_age_days)
    # 搜索下发之后管理员可能关了这个平台的开关：内容照常入库，但不再派取评论（执行端会回「不支持」）
    fetch_comments = platforms.has_capability(db, account.platform, "comments")
    for raw in result.get("items") or []:
        platform_item_id = str(raw.get("platform_item_id") or "")
        if not platform_item_id:
            continue
        item = db.scalar(
            select(Item).where(
                Item.campaign_id == campaign_id,
                Item.platform == account.platform,
                Item.platform_item_id == platform_item_id,
            )
        )
        if item is None:
            item = Item(
                workspace_id=account.workspace_id,
                campaign_id=campaign_id,
                platform=account.platform,
                platform_item_id=platform_item_id,
                url=raw.get("url"),
                title=raw.get("title"),
                content=raw.get("content"),
                author_uid=raw.get("author_uid"),
                author_name=raw.get("author_name"),
                like_count=int(raw.get("like_count") or 0),
                comment_count=int(raw.get("comment_count") or 0),
                keyword=_source_label(job),
                extra=raw.get("extra") or {},
            )
            db.add(item)
            db.flush()
        if not fetch_comments:
            continue
        if item.comments_fetched_at is not None and item.comments_fetched_at > utcnow() - timedelta(hours=consts.COMMENTS_REREAD_HOURS):
            continue
        # 读任务受限速时会排很久：这条内容已经有一个在排队或在读，就不再叠一个
        pending = db.scalar(
            select(Job.id).where(
                Job.kind == consts.KIND_FETCH_COMMENTS,
                Job.ref_type == "item",
                Job.ref_id == item.id,
                Job.status.in_([consts.JOB_QUEUED, consts.JOB_LEASED]),
            ).limit(1)
        )
        if pending:
            continue
        enqueue(
            db,
            kind=consts.KIND_FETCH_COMMENTS,
            account=account,
            payload={"campaign_id": campaign_id, "item": raw, "limit": limit, "max_age_days": max_age_days},
            ref_type="item",
            ref_id=item.id,
            dedupe_key=f"comments:{item.id}:{utcnow():%Y%m%d%H}",
        )


@register(consts.KIND_FETCH_COMMENTS)
def handle_fetch_comments(db: Session, job: Job, result: dict[str, Any]) -> None:
    """评论结果写入线索（契约第 30.2 节）。

    获客号读回来的评论先按关键词筛：设了筛选词的，不带词的评论不留。
    留下来的，开着 AI 筛选就记成新线索等打分；关着就直接算初级潜在客户，不花 AI 额度。
    """
    account = db.get(PlatformAccount, job.account_id)
    item = db.get(Item, job.ref_id) if job.ref_id else None
    if not account or not item:
        return
    now = utcnow()
    item.comments_fetched_at = now
    campaign_id = int((job.payload or {}).get("campaign_id") or item.campaign_id)
    campaign_row = db.get(Campaign, campaign_id)
    options = nurture.options_of(campaign_row)
    keywords = options["comment_keywords"]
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
    prospects = 0
    for raw in result.get("comments") or []:
        user = raw.get("user") or {}
        uid = str(user.get("platform_uid") or "")
        comment_id = str(raw.get("platform_comment_id") or "")
        content = str(raw.get("content") or "").strip()
        if not uid or not comment_id or len(content) < 2 or uid in own:
            continue
        matched = nurture.match_keywords(content, keywords)
        if keywords and not matched:
            continue
        exists = db.scalar(
            select(Lead.id).where(
                Lead.workspace_id == account.workspace_id,
                Lead.platform == account.platform,
                Lead.platform_comment_id == comment_id,
            )
        )
        if exists:
            continue
        lead = Lead(
            workspace_id=account.workspace_id,
            campaign_id=campaign_id,
            product_id=campaign_row.product_id if campaign_row else 0,
            platform=account.platform,
            item_id=item.id,
            source="comment",
            platform_comment_id=comment_id,
            parent_comment_id=raw.get("parent_comment_id"),
            platform_uid=uid,
            nickname=user.get("nickname"),
            avatar_url=user.get("avatar_url"),
            user_extra=user.get("extra") or {},
            comment_extra=raw.get("extra") or {},
            content=content,
            like_count=int(raw.get("like_count") or 0),
            ip_location=raw.get("ip_location"),
            status=consts.LEAD_NEW,
            found_by_account_id=account.id,
            matched=matched or None,
        )
        if not options["ai_filter"]:
            lead.status = consts.LEAD_QUALIFIED
            lead.reason = ("评论里提到：" + "、".join(matched[:5]))[:300] if matched else "没有设筛选词，也没让 AI 筛，读到的评论直接留下"
            lead.scored_at = now
            prospects += 1
        db.add(lead)
        add_usage(db, account.workspace_id, "leads", 1)
    if prospects:
        # 战报里「高意向线索」的口径：当天成为潜在客户的人数
        add_usage(db, account.workspace_id, "qualified", prospects)


@register(consts.KIND_REPLY_COMMENT)
@register(consts.KIND_COMMENT)
@register(consts.KIND_SEND_DM)
def handle_write_result(db: Session, job: Job, result: dict[str, Any]) -> None:
    """写任务结果更新触达动作与线索。"""
    action = db.get(OutreachAction, job.ref_id) if job.ref_type == "action" and job.ref_id else None
    if not action:
        return
    state = result.get("state")
    if job.status == consts.JOB_UNCERTAIN or state == consts.ACTION_UNCERTAIN:
        _mark_action_uncertain_result(db, action, job, result)
    elif job.status == consts.JOB_DONE or state == consts.ACTION_SENT:
        action.state = consts.ACTION_SENT
        action.sent_at = utcnow()
        action.platform_ref = result.get("platform_ref")
        _mark_lead_contacted(db, action)
        add_usage(db, action.workspace_id, action.kind, 1, account_id=action.account_id)
        add_usage(db, action.workspace_id, "sent", 1)
    else:
        action.state = consts.ACTION_FAILED
        action.error_code = job.error_code or result.get("error_code")
        action.error = job.error or result.get("error")
        if action.lead_id:
            lead = db.get(Lead, action.lead_id)
            if lead:
                lead.status = consts.LEAD_LOST if action.error_code in consts.DEAD_TARGET_ERRORS else consts.LEAD_QUALIFIED
    ids = getattr(job, "_artifact_ids", None) or []
    if ids and not action.artifact_id:
        action.artifact_id = ids[0]
    state = {consts.ACTION_SENT: consts.ACTIVITY_DONE, consts.ACTION_UNCERTAIN: consts.ACTIVITY_UNCERTAIN}.get(action.state, consts.ACTIVITY_FAILED)
    sync_action_activity(db, action, state)
    nurture.after_comment(db, action)
    inbox.after_send(db, action)


register(consts.KIND_SYNC_INBOX)(inbox.handle_sync_inbox)


def _mark_action_uncertain_result(db: Session, action: OutreachAction, job: Job, result: dict[str, Any]) -> None:
    action.state = consts.ACTION_UNCERTAIN
    action.error_code = job.error_code or result.get("error_code")
    action.error = job.error or result.get("error") or "发送结果不确定，请人工核对"
    _mark_lead_contacted(db, action)
    add_usage(db, action.workspace_id, action.kind, 1, account_id=action.account_id)
    add_usage(db, action.workspace_id, "sent", 1)


def _mark_lead_contacted(db: Session, action: OutreachAction) -> None:
    if not action.lead_id:
        return
    lead = db.get(Lead, action.lead_id)
    if lead:
        lead.status = consts.LEAD_CONTACTED


_SINGLE_TARGET = {consts.KIND_LIKE: "item", consts.KIND_FAVORITE: "item", consts.KIND_FOLLOW: "user"}


@register(consts.KIND_LIKE)
@register(consts.KIND_FAVORITE)
@register(consts.KIND_FOLLOW)
def handle_engage_result(db: Session, job: Job, result: dict[str, Any]) -> None:
    """单独成任务的点赞、收藏、关注：记一条活动，做成了计当天用量。"""
    account = db.get(PlatformAccount, job.account_id) if job.account_id else None
    if not account:
        return
    state = result.get("state")
    if job.status == consts.JOB_UNCERTAIN or state == consts.ACTION_UNCERTAIN:
        activity_state = consts.ACTIVITY_UNCERTAIN
    elif job.status == consts.JOB_DONE and state in (None, consts.ACTION_SENT):
        activity_state = consts.ACTIVITY_DONE
    else:
        activity_state = consts.ACTIVITY_FAILED
    payload = job.payload or {}
    raw = payload.get(_SINGLE_TARGET[job.kind]) if isinstance(payload.get(_SINGLE_TARGET[job.kind]), dict) else {}
    target = {
        "kind": "user" if job.kind == consts.KIND_FOLLOW else "post",
        "title": str(raw.get("title") or "")[:120],
        "author": str(raw.get("author_name") or raw.get("nickname") or "")[:60],
        "url": str(raw.get("url") or raw.get("profile_url") or "")[:500],
    }
    ids = getattr(job, "_artifact_ids", None) or []
    add_activity(
        db,
        account.id,
        account.workspace_id,
        account.platform,
        consts.JOB_ACTION[job.kind],
        activity_state,
        target=target,
        reason=str(payload.get("reason") or "")[:200] or None,
        artifact_id=ids[0] if ids else None,
        job_id=job.id,
        error=(job.error or result.get("error")) if activity_state == consts.ACTIVITY_FAILED else None,
    )
    if activity_state != consts.ACTIVITY_FAILED:
        add_usage(db, account.workspace_id, consts.JOB_ACTION[job.kind], 1, account_id=account.id)
    if job.ref_type == "lead":
        nurture.after_engage(db, job)


_BROWSE_COUNTS = ("viewed", "liked", "favorited", "followed", "commented")


@register(consts.KIND_BROWSE)
def handle_browse(db: Session, job: Job, result: dict[str, Any]) -> None:
    """一次浏览：收成一条 BrowseSession，里面做的每个写动作各记一条活动并计用量。失败时已做的部分照收。"""
    account = db.get(PlatformAccount, job.account_id) if job.account_id else None
    if not account or not isinstance(result, dict):
        return
    session = db.scalar(select(BrowseSession).where(BrowseSession.job_id == job.id))
    if session is None:
        session = BrowseSession(workspace_id=account.workspace_id, account_id=account.id, platform=account.platform, job_id=job.id, started_at=job.leased_at or utcnow())
        db.add(session)
    elif session.ended_at is not None:
        return
    now = utcnow()
    session.ended_at = now
    session.minutes = _int(result.get("minutes"))
    for key in _BROWSE_COUNTS:
        setattr(session, key, _int(result.get(key)))
    session.summary = str(result.get("summary") or "")[:300]
    db.flush()
    add_usage(db, account.workspace_id, "browse", session.minutes, account_id=account.id)
    for entry in result.get("actions") or []:
        if not isinstance(entry, dict) or entry.get("action") not in ("like", "favorite", "follow", "comment"):
            continue
        state = entry.get("state") if entry.get("state") in (consts.ACTIVITY_DONE, consts.ACTIVITY_FAILED, consts.ACTIVITY_UNCERTAIN) else consts.ACTIVITY_FAILED
        target = entry.get("target") if isinstance(entry.get("target"), dict) else {}
        artifact = entry.get("artifact_id")
        add_activity(
            db,
            account.id,
            account.workspace_id,
            account.platform,
            entry["action"],
            state,
            target={
                "kind": target.get("kind") if target.get("kind") in ("post", "comment", "user") else "post",
                "title": str(target.get("title") or "")[:120],
                "author": str(target.get("author") or "")[:60],
                "url": str(target.get("url") or "")[:500],
            },
            text=str(entry.get("text") or "")[:500] or None,
            reason=str(entry.get("reason") or "")[:200] or None,
            artifact_id=artifact if isinstance(artifact, int) and not isinstance(artifact, bool) else None,
            session_id=session.id,
            job_id=job.id,
            error=str(entry.get("error") or "")[:300] or None if state == consts.ACTIVITY_FAILED else None,
            created_at=now,
        )
        if state != consts.ACTIVITY_FAILED:
            add_usage(db, account.workspace_id, entry["action"], 1, account_id=account.id)


def _int(value: Any) -> int:
    if isinstance(value, bool):
        return 0
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError):
        return 0
