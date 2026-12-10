"""营销域的调度任务（契约第 9 节）。`api/worker.py` 把这里的 `JOBS` 合并进自己的注册表。

每项是 `任务名: (间隔秒数, 函数)`，函数签名 `(db: Session) -> int`，返回本次处理的条数。
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path
import hashlib
import random

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from .. import notify
from ..core.config import get_settings
from ..core.db import utcnow
from ..core.errors import AppError
from ..models import Workspace, WorkspaceSubscription
from ..workspaces.service import is_active
from . import consts, platforms
from .human_errors import human_error
from .browse import job_mk_routine
from .grants import check_and_record
from .inbox import job_mk_inbox, job_mk_inbox_reply
from .limits import can_dispatch_account, paced_gap_s
from .models import Activity, Artifact, BrowseSession, Job, LiveEvent, PlatformAccount, Runner, RunnerPairCode
from .nurture import job_mk_nurture, options_of
from .models import Campaign, Item, Lead, OutreachAction, Product
from .payloads import write_job_payload
from .phase2_service import active_subscription, add_usage, create_draft_action, product_brief, llm_config
from ..ai import CommentInput, score_comments
from .queue import enqueue, expire_leases
from .utils import is_runner_online, owner_id_of, version_at_least


def job_mk_leases(db: Session) -> int:
    """处理营销任务租约过期与登录任务过期。"""
    now = utcnow()
    count = expire_leases(db, now)
    for job in db.scalars(
        select(Job).where(
            Job.kind == consts.KIND_LOGIN,
            Job.status.in_([consts.JOB_FAILED, consts.JOB_EXPIRED]),
            Job.finished_at >= now - timedelta(minutes=5),
        )
    ).all():
        account = db.get(PlatformAccount, job.account_id) if job.account_id else None
        if account and account.state != consts.ACCOUNT_REMOVED:
            account.state = consts.ACCOUNT_NEED_LOGIN
            account.status_note = human_error(job.error_code, job.error, fallback="登录没成功，请重新扫码")[:200]
    rows = db.scalars(
        select(Job).where(
            Job.kind == consts.KIND_LOGIN,
            Job.status == consts.JOB_QUEUED,
            Job.created_at <= now - timedelta(minutes=30),
        )
    ).all()
    for job in rows:
        runner = db.get(Runner, job.runner_id)
        if runner and is_runner_online(runner):
            continue
        account = db.get(PlatformAccount, job.account_id) if job.account_id else None
        job.status = consts.JOB_EXPIRED
        job.error_code = consts.ERR_TIMEOUT
        job.error = "脉客助手离线，登录任务已过期"
        job.finished_at = now
        if account:
            account.state = consts.ACCOUNT_NEED_LOGIN
            account.status_note = "脉客助手离线，登录已超时，请重新扫码"
        count += 1
    db.commit()
    return count


def job_mk_health(db: Session) -> int:
    """给长时间未检查的活跃账号下发会话检查。"""
    now = utcnow()
    count = 0
    for account in db.scalars(
        select(PlatformAccount).where(
            PlatformAccount.state == consts.ACCOUNT_ACTIVE,
            (PlatformAccount.last_check_at.is_(None)) | (PlatformAccount.last_check_at <= now - timedelta(hours=6)),
        )
    ).all():
        sub = db.scalar(select(WorkspaceSubscription).where(WorkspaceSubscription.workspace_id == account.workspace_id))
        if not is_active(sub):
            continue
        runner = db.get(Runner, account.runner_id) if account.runner_id else None
        if not is_runner_online(runner):
            user_id = owner_id_of(db, account.workspace_id)
            just_offline = bool(
                runner
                and runner.last_seen_at
                and runner.last_seen_at >= now - timedelta(hours=24)
                and runner.last_seen_at <= now - timedelta(minutes=10)
            )
            if user_id and just_offline:
                notify.send(
                    db,
                    user_id,
                    "marketing",
                    "脉客助手离线了",
                    f"{runner.name if runner else '脉客助手'} 暂时离线，请打开电脑上的脉客助手后再继续。",
                    "/runners",
                    f"runner-offline:{account.runner_id}:{now:%Y%m%d}",
                )
            continue
        enqueue(
            db,
            kind=consts.KIND_CHECK_SESSION,
            account=account,
            payload={},
            ref_type="account",
            ref_id=account.id,
            dedupe_key=f"check:{account.id}:{now:%Y%m%d%H}",
        )
        count += 1
    db.commit()
    return count


def cleanup(db: Session) -> int:
    """清理过期营销域数据，供通用 cleanup 调用或测试直接调用。"""
    now = utcnow()
    count = db.execute(delete(Job).where(Job.finished_at < now - timedelta(days=14))).rowcount or 0
    for artifact in db.scalars(select(Artifact).where(Artifact.created_at < now - timedelta(days=90))).all():
        target = Path(get_settings().artifact_dir) / artifact.path
        try:
            if target.exists():
                target.unlink()
        except OSError:
            pass
        db.delete(artifact)
        count += 1
    count += db.execute(delete(RunnerPairCode).where(RunnerPairCode.expires_at < now, RunnerPairCode.used_at.is_(None))).rowcount or 0
    keep = now - timedelta(days=consts.ACTIVITY_KEEP_DAYS)
    count += db.execute(delete(Activity).where(Activity.created_at < keep)).rowcount or 0
    count += db.execute(delete(BrowseSession).where(BrowseSession.started_at < keep)).rowcount or 0
    count += db.execute(delete(LiveEvent).where(LiveEvent.created_at < now - timedelta(days=consts.LIVE_KEEP_DAYS))).rowcount or 0
    db.commit()
    return count


def job_mk_scan(db: Session, now: datetime | None = None, rng: random.Random | None = None) -> int:
    """为到期的获客任务下发搜索。有对标账号时先看对标，看完再按定位去全网搜。

    活跃时段里上一轮读完、歇够了就接着下一轮，不等扫描间隔；不在活跃时段按扫描间隔来。
    """
    from .discover import catch_up_wide_search, configured_queries, enqueue_searches, next_sort, ready_for_next_round, risk_cooling
    from .limits import active_now

    now = now or utcnow()
    rng = rng or random.Random()
    count = catch_up_wide_search(db, now)
    campaigns = db.scalars(
        select(Campaign).where(Campaign.status == "active", Campaign.next_scan_at.is_not(None)).order_by(Campaign.id)
    ).all()
    for campaign in campaigns:
        if not active_subscription(db, campaign.workspace_id):
            continue
        if campaign.next_scan_at > now:
            workspace = db.get(Workspace, campaign.workspace_id)
            if not active_now(workspace.settings if workspace else None, now) or not ready_for_next_round(db, campaign, now):
                continue
        accounts = [
            db.get(PlatformAccount, account_id)
            for account_id in (campaign.account_ids or [])
        ]
        accounts = [
            account for account in accounts
            if account and account.state == consts.ACCOUNT_ACTIVE
            and is_runner_online(db.get(Runner, account.runner_id) if account.runner_id else None)
            # 刚碰到验证码、频繁：重新登录了也先歇着，别马上再搜
            and not risk_cooling(db, account.id, now)
        ]
        if not accounts:
            continue
        wave = f"{now:%Y%m%d%H%M}"
        sort = next_sort(db, campaign)
        searchers = [account for account in accounts if platforms.has_capability(db, account.platform, "search")]
        readers: dict[str, list[PlatformAccount]] = {}
        for account in accounts:
            if platforms.has_capability(db, account.platform, consts.KIND_USER_POSTS):
                readers.setdefault(account.platform, []).append(account)
        benchmarks = 0
        for index, target in enumerate(campaign.benchmarks or []):
            same = readers.get(str(target.get("platform") or ""))
            url = str(target.get("url") or "")
            if not same or not url:
                continue
            account = same[index % len(same)]
            enqueue(
                db,
                kind=consts.KIND_USER_POSTS,
                account=account,
                payload={
                    "campaign_id": campaign.id,
                    "url": url,
                    "name": target.get("name") or "",
                    "limit": campaign.max_items,
                    "wave": wave,
                    "sort": sort,
                },
                ref_type="campaign",
                ref_id=campaign.id,
                run_after=now,
                dedupe_key=f"bench:{campaign.id}:{account.platform}:{hashlib.sha1(url.encode()).hexdigest()[:16]}:{wave}",
            )
            benchmarks += 1
            count += 1
        # 这一轮派得出对标时，全网搜索等对标任务结束再排；派不出就仍按关键词立刻搜
        if benchmarks == 0:
            count += enqueue_searches(db, campaign, searchers, configured_queries(campaign), now, wave, sort)
        campaign.last_scan_at = now
        campaign.next_scan_at = now + timedelta(minutes=campaign.scan_interval_min)
    db.commit()
    return count


def job_mk_score(db: Session, now: datetime | None = None, rng: random.Random | None = None) -> int:
    """用 AI 给新线索打分。获客任务关了 AI 筛选的，留在「新线索」里的直接算潜在客户，不调模型（契约第 30.2 节）。"""
    now = now or utcnow()
    count = 0
    leads = db.scalars(select(Lead).where(Lead.status == consts.LEAD_NEW).order_by(Lead.id).limit(40)).all()
    if not leads:
        return 0
    grouped: dict[int, list[Lead]] = {}
    filters: dict[int, bool] = {}
    passed: dict[int, int] = {}
    for lead in leads:
        if lead.campaign_id not in filters:
            filters[lead.campaign_id] = options_of(db.get(Campaign, lead.campaign_id))["ai_filter"]
        if not filters[lead.campaign_id]:
            # 入库之后商家才关掉 AI 筛选：这些还没打分的不再等模型
            lead.status = consts.LEAD_QUALIFIED
            lead.reason = ("评论里提到：" + "、".join(str(word) for word in (lead.matched or [])[:5]))[:300] if lead.matched else "没让 AI 筛，读到的评论直接留下"
            lead.scored_at = now
            passed[lead.workspace_id] = passed.get(lead.workspace_id, 0) + 1
            count += 1
            continue
        grouped.setdefault(lead.product_id, []).append(lead)
    for workspace_id, value in passed.items():
        add_usage(db, workspace_id, "qualified", value)
    cfg = llm_config(db)
    for product_id, rows in grouped.items():
        product = db.get(Product, product_id)
        if not product:
            continue
        # 带上评论所在帖子的标题和正文：「求脚本」「求一个」这类短评论离开帖子就看不出在要什么
        items = {item.id: item for item in db.scalars(select(Item).where(Item.id.in_({lead.item_id for lead in rows if lead.item_id}))).all()}
        comments = [
            CommentInput(
                ref=str(lead.id),
                text=lead.content,
                source=lead.source or "comment",
                nickname=lead.nickname or "",
                item_title=(items[lead.item_id].title or "") if lead.item_id in items else "",
                item_content=(items[lead.item_id].content or "") if lead.item_id in items else "",
            )
            for lead in rows
        ]
        try:
            scores, usage = score_comments(cfg, product_brief(product), comments, platform=rows[0].platform)
        except Exception:
            continue
        by_ref = {score.ref: score for score in scores}
        qualified = 0
        for lead in rows:
            score = by_ref.get(str(lead.id))
            if not score:
                continue
            campaign = db.get(Campaign, lead.campaign_id)
            lead.score = score.score
            lead.intent = score.intent
            lead.reason = score.reason
            lead.tags = list(score.tags)
            lead.scored_at = now
            lead.status = (
                consts.LEAD_QUALIFIED
                if score.score >= (campaign.min_score if campaign else 60)
                else consts.LEAD_UNQUALIFIED
            )
            qualified += lead.status == consts.LEAD_QUALIFIED
            count += 1
        # 战报里「高意向线索」取的就是这个计数：线索之后会变成已起草、已触达，按状态数不出当天达标了几条
        add_usage(db, rows[0].workspace_id, "qualified", qualified)
        add_usage(db, rows[0].workspace_id, "ai_units", len(rows) * consts.AI_UNITS_SCORE)
        add_usage(db, rows[0].workspace_id, "ai_tokens_in", usage.tokens_in)
        add_usage(db, rows[0].workspace_id, "ai_tokens_out", usage.tokens_out)
    db.commit()
    return count


def job_mk_draft(db: Session, now: datetime | None = None, rng: random.Random | None = None) -> int:
    """为合格线索生成草稿。先起草哪些、只起草哪个时间段的评论，按各个获客任务自己的设置（engage_order、engage_time_range）。"""
    from .engage_order import order_leads
    from .nurture import engage_window, options_of
    from .time_filter import in_time_window

    now = now or utcnow()
    count = 0
    # 获客号回不回复评论是可选的（契约第 30.2 节）：没开的任务，潜在客户留给养号，这里不碰
    campaigns = db.scalars(select(Campaign).where(Campaign.auto_draft.is_(True)).order_by(Campaign.id)).all()
    for campaign in campaigns:
        if count >= 20:
            break
        if not active_subscription(db, campaign.workspace_id):
            continue
        options = options_of(campaign)
        start_at, end_at = engage_window(options, now)
        stmt = select(Lead).where(Lead.status == consts.LEAD_QUALIFIED, Lead.campaign_id == campaign.id)
        # 时间段先在查询里筛：不然排在前面的一百条都在时间段外面时，后面合适的永远轮不到
        moment = func.coalesce(Lead.content_at, Lead.created_at)
        if start_at is not None:
            stmt = stmt.where(moment >= start_at)
        if end_at is not None:
            stmt = stmt.where(moment < end_at)
        for lead in db.scalars(order_leads(stmt, options["engage_order"]).limit(100)).all():
            if count >= 20:
                break
            if not in_time_window(lead.content_at or lead.created_at, start_at, end_at):
                continue
            account = db.get(PlatformAccount, lead.found_by_account_id) if lead.found_by_account_id else None
            if not account or account.state != consts.ACCOUNT_ACTIVE:
                continue
            try:
                create_draft_action(db, lead, account, consts.ACTION_KIND_REPLY, auto=(account.mode == consts.MODE_AUTO))
                count += 1
            except Exception:
                continue
    db.commit()
    return count


def job_mk_dispatch(db: Session, now: datetime | None = None, rng: random.Random | None = None) -> int:
    """把已审核动作下发为写任务。

    由线索来的获客回复，先发哪些、只发哪个时间段的评论，按它所属获客任务的设置（engage_order、engage_time_range）：
    设置是在起草之后改的也算数，时间段外的留着不发（不记失败），改回来就接着发。
    """
    from .engage_order import dispatch_key, lead_moment
    from .nurture import engage_window
    from .time_filter import in_time_window

    now = now or utcnow()
    rng = rng or random.Random()
    count = 0
    rows = db.execute(
        select(OutreachAction, Lead)
        .outerjoin(Lead, Lead.id == OutreachAction.lead_id)
        .where(OutreachAction.state == consts.ACTION_APPROVED)
        .order_by(OutreachAction.id)
    ).all()
    rules: dict[int, tuple[str, datetime | None, datetime | None]] = {}

    def rule_of(campaign_id: int | None) -> tuple[str, datetime | None, datetime | None]:
        if not campaign_id:
            return "", None, None
        if campaign_id not in rules:
            options = options_of(db.get(Campaign, campaign_id))
            rules[campaign_id] = (options["engage_order"], *engage_window(options, now))
        return rules[campaign_id]

    def scouted(action: OutreachAction, lead: Lead | None) -> Lead | None:
        """只有「获客号回复线索的那条评论」受这两项设置管；养号的点赞评论、回复自己作品下的评论照旧。"""
        return lead if action.kind == consts.ACTION_KIND_REPLY and action.conversation_id is None else None

    ordered = sorted(rows, key=lambda row: dispatch_key(rule_of(row[0].campaign_id)[0], row[0], scouted(row[0], row[1])))
    for action, lead in ordered:
        if action.job_id:
            continue
        if scouted(action, lead) is not None:
            _, start_at, end_at = rule_of(action.campaign_id)
            if not in_time_window(lead_moment(lead), start_at, end_at):
                continue
        account = db.get(PlatformAccount, action.account_id)
        if not account or account.state != consts.ACCOUNT_ACTIVE or not active_subscription(db, action.workspace_id):
            continue
        # 平台的这项能力被管理员关掉时，与「账号没有该能力」同样处理：留着不发
        if not platforms.has_capability(db, account.platform, action.kind):
            continue
        runner = db.get(Runner, account.runner_id) if account.runner_id else None
        if not is_runner_online(runner):
            continue
        # 老版本脉客助手不认识附图，会只发文字；带图的等它升级后再发
        if action.image_ids and not version_at_least(runner.version, consts.RUNNER_IMAGES_VERSION):
            continue
        # 契约第 9 节的其余条件一条不少：执行位、活跃时段、距上次发送的间隔、当日上限、没有排队或执行中的写任务
        workspace = db.get(Workspace, action.workspace_id)
        # 回复别人在我作品下的评论不设每日上限，间隔、活跃时段、风控暂停照旧
        daily = action.conversation_id is None
        # 契约第 28 节：总开关、授权、当天次数，不满足的记一条 skipped
        if not check_and_record(db, account, action.kind, now=now, workspace=workspace, daily=daily):
            continue
        if not can_dispatch_account(db, account, action.kind, workspace_settings=workspace.settings if workspace else None, now=now, daily=daily):
            continue
        try:
            payload = write_job_payload(db, action)
        except AppError as exc:
            action.state = consts.ACTION_FAILED
            action.error_code = exc.code
            action.error = str(exc)
            continue
        job = enqueue(
            db,
            kind=consts.ACTION_JOB_KIND[action.kind],
            account=account,
            payload=payload,
            ref_type="action",
            ref_id=action.id,
        )
        action.state = consts.ACTION_QUEUED
        action.job_id = job.id
        action.queued_at = now
        gap = paced_gap_s(db, account, action.kind, workspace_settings=workspace.settings if workspace else None, now=now, rng=rng, daily=daily)
        account.next_action_at = now + timedelta(seconds=gap)
        count += 1
    db.commit()
    return count


JOBS: dict[str, tuple[int, Callable[[Session], int]]] = {
    "mk_leases": (30, job_mk_leases),
    "mk_health": (300, job_mk_health),
    "mk_cleanup": (3600, cleanup),
    "mk_scan": (60, job_mk_scan),
    "mk_score": (30, job_mk_score),
    "mk_draft": (30, job_mk_draft),
    "mk_dispatch": (20, job_mk_dispatch),
    "mk_nurture": (30, job_mk_nurture),
    "mk_routine": (60, job_mk_routine),
    "mk_inbox": (60, job_mk_inbox),
    "mk_inbox_reply": (30, job_mk_inbox_reply),
}
