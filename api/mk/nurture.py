"""养号互动（契约第 30.2 节）。

获客号只负责找人：读评论、按关键词筛、可选让 AI 再筛一遍，留下来的是「初级潜在客户」。
养号接手这些人：进对方主页 → 给最近的一条作品点赞 → 留一句评论（可选关注）。

没有新的执行端任务种类：进主页是 user_posts 读任务（ref_type="lead"），点赞、关注是现成的写任务，
评论是一条触达动作（先给商家看还是直接发，按养号的评论授权）。每个动作照常过授权和当天次数。
"""

from __future__ import annotations

import logging
import random
from datetime import datetime, timedelta
from typing import Any
from urllib.parse import quote, urlencode

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..ai import AiError, draft_message, risk_words_for
from ..core import site
from ..core.db import utcnow
from ..core.errors import AppError
from ..core.util import iso
from ..models import Workspace
from . import aiquota, consts, platforms
from .grants import gate_reason, grants_of, remaining, sync_action_activity
from .limits import active_now, is_seat_allowed
from .models import BlacklistEntry, Campaign, Job, Lead, OutreachAction, PlatformAccount, Product, Runner
from .payloads import user_payload
from .queue import enqueue
from .engage_order import clean_engage_order
from .time_filter import clean_date_str, in_time_window, parse_date_boundary, resolve_time_window, valid_time_range
from .utils import is_runner_online

log = logging.getLogger("mk.nurture")

KEYWORDS_MAX = 30
KEYWORD_LEN = 20
DEFAULT_ACTIONS = ("like", "comment")
BATCH = 20                  # 每个获客任务每轮最多安排多少人
PER_ACCOUNT_OPEN = 2        # 每个养号同时最多排着几个「进主页」
VISIT_GAP = (40, 150)       # 同一个养号两次进主页之间隔多少秒
SWEEP_MINUTES = 20          # 「正在进主页」超过这么久没有回音就去看一眼任务
ACTION_NAMES = {"like": "点赞", "comment": "评论", "follow": "关注"}
# 给起草模型的补充要求：这是暖场，不是推销
COMMENT_HINT = "这是养号互动：对方是潜在客户，这条评论发在对方自己的作品下面。只真诚地回应作品里具体的一点，像路过的普通用户，不推销、不提自己的产品、不提问价格。"

_OPEN_JOBS = (consts.JOB_QUEUED, consts.JOB_LEASED)
_OPEN_ACTIONS = (consts.ACTION_DRAFT, consts.ACTION_APPROVED, consts.ACTION_QUEUED, consts.ACTION_SENDING)
_ACTIVE_STATES = (consts.NURTURE_VISITING, consts.NURTURE_ENGAGING, consts.NURTURE_DONE)


# ───────────────────────── 设置 ─────────────────────────
def clean_options(raw: Any) -> dict[str, Any]:
    """获客任务的筛选、养号和回复默认附图设置收敛成固定的五项。"""
    raw = raw if isinstance(raw, dict) else {}
    words: list[str] = []
    for item in raw.get("comment_keywords") if isinstance(raw.get("comment_keywords"), (list, tuple)) else ():
        word = str(item).strip()[:KEYWORD_LEN]
        if word and word not in words:
            words.append(word)
    wanted = raw.get("nurture_actions") if isinstance(raw.get("nurture_actions"), (list, tuple)) else ()
    actions = [action for action in consts.NURTURE_ACTIONS if action in wanted]
    image_id = raw.get("reply_image_id")
    time_range = raw.get("engage_time_range") if valid_time_range(raw.get("engage_time_range")) else ""
    return {
        "comment_keywords": words[:KEYWORDS_MAX],
        "ai_filter": raw.get("ai_filter") is not False,
        "nurture_enabled": raw.get("nurture_enabled") is True,
        "nurture_actions": actions or list(DEFAULT_ACTIONS),
        "reply_image_id": image_id if isinstance(image_id, int) and not isinstance(image_id, bool) and image_id > 0 else None,
        "engage_time_range": time_range,
        "engage_date_from": clean_date_str(raw.get("engage_date_from")) if time_range == "custom" else "",
        "engage_date_to": clean_date_str(raw.get("engage_date_to")) if time_range == "custom" else "",
        "engage_order": clean_engage_order(raw.get("engage_order")),
    }


def engage_window(options: dict[str, Any], now: datetime | None = None) -> tuple[datetime | None, datetime | None]:
    """根据获客任务的互动时间设置，返回 (start_utc, end_utc) 半开区间；不限时为 (None, None)。"""
    mode = str(options.get("engage_time_range") or "")
    if not mode:
        return None, None
    return resolve_time_window(mode, options.get("engage_date_from"), options.get("engage_date_to"), now=now)


def options_of(campaign: Campaign | None) -> dict[str, Any]:
    """老任务没有这一栏：按 AI 筛选、不按词筛、不养号处理。"""
    return clean_options(campaign.options if campaign is not None else None)


def match_keywords(text: str, keywords: list[str]) -> list[str]:
    """评论里出现了哪些筛选词（不分大小写）。"""
    low = str(text or "").casefold()
    return [word for word in keywords if word.casefold() in low]


def profile_url(lead: Lead) -> str | None:
    """这个人的主页地址：采集时带回来的优先，否则按平台拼。拼不出来返回 None。"""
    extra = lead.user_extra if isinstance(lead.user_extra, dict) else {}
    known = str(extra.get("profile_url") or "")
    if known.startswith(("https://", "http://")):
        return known[:500]
    uid = str(lead.platform_uid or "")
    if not uid:
        return None
    if lead.platform == "douyin":
        return "https://www.douyin.com/user/" + quote(uid, safe="")
    if lead.platform == "xhs":
        url = "https://www.xiaohongshu.com/user/profile/" + quote(uid, safe="")
        token = str(extra.get("xsec_token") or "")
        return url + "?" + urlencode({"xsec_token": token, "xsec_source": "pc_note"}) if token else url
    return None


# ───────────────────────── 账号 ─────────────────────────
def nurture_accounts(db: Session, workspace_id: int, platform: str | None = None) -> list[PlatformAccount]:
    """去互动用的账号：用途是「养号」或「都做」、状态正常，按 id 升序。"""
    stmt = select(PlatformAccount).where(
        PlatformAccount.workspace_id == workspace_id,
        PlatformAccount.state == consts.ACCOUNT_ACTIVE,
        PlatformAccount.purpose.in_(consts.NURTURE_PURPOSES),
    )
    if platform:
        stmt = stmt.where(PlatformAccount.platform == platform)
    return list(db.scalars(stmt.order_by(PlatformAccount.id)).all())


def _open_jobs(db: Session, account_id: int, kind: str) -> int:
    return int(
        db.scalar(
            select(func.count()).select_from(Job).where(Job.account_id == account_id, Job.kind == kind, Job.ref_type == "lead", Job.status.in_(_OPEN_JOBS))
        )
        or 0
    )


def _room(db: Session, account: PlatformAccount, action: str, now: datetime) -> int:
    """这个养号今天还能做几次这个动作。没授权、平台没开放算 0；已经排着还没做的要扣掉。"""
    if gate_reason(db, account, action) is not None or not platforms.has_capability(db, account.platform, action):
        return 0
    left = remaining(db, account, action, now)
    if action == consts.ACTION_KIND_COMMENT:
        pending = int(
            db.scalar(
                select(func.count()).select_from(OutreachAction).where(
                    OutreachAction.account_id == account.id,
                    OutreachAction.kind == consts.ACTION_KIND_COMMENT,
                    OutreachAction.state.in_(_OPEN_ACTIONS),
                )
            )
            or 0
        )
    else:
        pending = _open_jobs(db, account.id, action)
    return max(0, left - pending)


def _ready(db: Session, workspace_id: int, platform: str, actions: list[str], now: datetime) -> list[list[Any]]:
    """现在能接活的养号，每项是 [账号, 已经排着几个进主页]。"""
    if not platforms.has_capability(db, platform, consts.KIND_USER_POSTS):
        return []
    out: list[list[Any]] = []
    for account in nurture_accounts(db, workspace_id, platform):
        if not is_seat_allowed(db, account):
            continue
        if not is_runner_online(db.get(Runner, account.runner_id) if account.runner_id else None):
            continue
        waiting = _open_jobs(db, account.id, consts.KIND_USER_POSTS)
        if waiting >= PER_ACCOUNT_OPEN:
            continue
        if not any(_room(db, account, action, now) > 0 for action in actions):
            continue
        out.append([account, waiting])
    return out


# ───────────────────────── 安排 ─────────────────────────
def _skip(lead: Lead, note: str, now: datetime | None = None) -> None:
    lead.nurture_state = consts.NURTURE_SKIPPED
    lead.nurture_note = note[:200]
    lead.nurture_at = now or utcnow()


def _own_uids(db: Session, workspace_id: int) -> set[tuple[str, str]]:
    rows = db.execute(
        select(PlatformAccount.platform, PlatformAccount.platform_uid).where(
            PlatformAccount.workspace_id == workspace_id,
            PlatformAccount.state != consts.ACCOUNT_REMOVED,
            PlatformAccount.platform_uid.is_not(None),
        )
    ).all()
    return {(platform, uid) for platform, uid in rows if uid}


def _blacklisted(db: Session, lead: Lead) -> bool:
    rows = db.scalars(select(BlacklistEntry).where(BlacklistEntry.workspace_id == lead.workspace_id)).all()
    for row in rows:
        if row.platform and row.platform != lead.platform:
            continue
        if row.platform_uid and row.platform_uid == lead.platform_uid:
            return True
        if row.keyword and (row.keyword in (lead.nickname or "") or row.keyword in (lead.content or "")):
            return True
    return False


def _person_taken(db: Session, lead: Lead) -> bool:
    """同一个人在别的评论里已经安排过互动。"""
    return bool(
        db.scalar(
            select(Lead.id).where(
                Lead.workspace_id == lead.workspace_id,
                Lead.platform == lead.platform,
                Lead.platform_uid == lead.platform_uid,
                Lead.id != lead.id,
                Lead.nurture_state.in_(_ACTIVE_STATES),
            ).limit(1)
        )
    )


def job_mk_nurture(db: Session, now: datetime | None = None, rng: random.Random | None = None) -> int:
    """把还没人接的初级潜在客户分给养号：先下发「进主页」，回来之后再点赞、评论（见 after_visit）。"""
    from .phase2_service import active_subscription

    now = now or utcnow()
    rng = rng or random.Random()
    count = _sweep(db, now)
    campaigns = db.scalars(select(Campaign).where(Campaign.status == "active").order_by(Campaign.id)).all()
    for campaign in campaigns:
        options = options_of(campaign)
        if not options["nurture_enabled"]:
            continue
        workspace = db.get(Workspace, campaign.workspace_id)
        if workspace is None or workspace.automation_paused_at is not None:
            continue
        if not active_subscription(db, campaign.workspace_id) or not active_now(workspace.settings, now):
            continue
        start_at, end_at = engage_window(options, now)
        lead_time = func.coalesce(Lead.content_at, Lead.created_at)
        stmt = select(Lead).where(
            Lead.campaign_id == campaign.id,
            Lead.status.in_(consts.LEAD_PROSPECT_STATES),
            Lead.nurture_state.is_(None),
            Lead.source == "comment",
        )
        if start_at is not None:
            stmt = stmt.where(lead_time >= start_at)
        if end_at is not None:
            stmt = stmt.where(lead_time < end_at)
        leads = db.scalars(stmt.order_by(Lead.id).limit(BATCH)).all()
        if not leads:
            continue
        own = _own_uids(db, campaign.workspace_id)
        pools: dict[str, list[list[Any]]] = {}
        for lead in leads:
            if (lead.platform, lead.platform_uid) in own:
                _skip(lead, "这是自己的账号", now)
                continue
            if _blacklisted(db, lead):
                _skip(lead, "在黑名单里", now)
                continue
            if _person_taken(db, lead):
                _skip(lead, "这个人已经安排过互动", now)
                continue
            url = profile_url(lead)
            if not url:
                _skip(lead, "拿不到对方的主页地址", now)
                continue
            if lead.platform not in pools:
                pools[lead.platform] = _ready(db, campaign.workspace_id, lead.platform, options["nurture_actions"], now)
            pool = pools[lead.platform]
            if not pool:
                continue
            pool.sort(key=lambda row: (row[1], row[0].id))
            account, waiting = pool[0]
            try:
                enqueue(
                    db,
                    kind=consts.KIND_USER_POSTS,
                    account=account,
                    payload={
                        "url": url,
                        "name": lead.nickname or "",
                        "limit": consts.NURTURE_POSTS,
                        "nurture": True,
                        "lead_id": lead.id,
                        "campaign_id": lead.campaign_id,
                    },
                    ref_type="lead",
                    ref_id=lead.id,
                    # 不用去重键：只有「还没安排」的线索会走到这里，同一个事务里就改成「正在进主页」了
                    run_after=now + timedelta(seconds=waiting * rng.randint(*VISIT_GAP)),
                )
            except AppError:
                pool.pop(0)
                continue
            lead.nurture_state = consts.NURTURE_VISITING
            lead.nurture_account_id = account.id
            lead.nurture_at = now
            lead.nurture_note = None
            pool[0][1] = waiting + 1
            if pool[0][1] >= PER_ACCOUNT_OPEN:
                pool.pop(0)
            count += 1
    db.commit()
    return count


def _sweep(db: Session, now: datetime) -> int:
    """兜底：进主页的任务没了回音、互动里的动作被商家拿掉或过期了，把线索的进度收个尾。"""
    count = 0
    stale = now - timedelta(minutes=SWEEP_MINUTES)
    visiting = db.scalars(
        select(Lead).where(Lead.nurture_state == consts.NURTURE_VISITING, Lead.nurture_at < stale).order_by(Lead.id).limit(50)
    ).all()
    for lead in visiting:
        job = db.scalar(
            select(Job).where(Job.ref_type == "lead", Job.ref_id == lead.id, Job.kind == consts.KIND_USER_POSTS).order_by(Job.id.desc()).limit(1)
        )
        if job is not None and job.status in _OPEN_JOBS:
            continue
        _skip(lead, (job.error if job is not None and job.error else "进主页没成功"), now)
        count += 1
    engaging = db.scalars(
        select(Lead).where(Lead.nurture_state == consts.NURTURE_ENGAGING, Lead.nurture_at < now - timedelta(minutes=2)).order_by(Lead.id).limit(100)
    ).all()
    for lead in engaging:
        settle(db, lead, now)
        count += lead.nurture_state != consts.NURTURE_ENGAGING
    return count


# ───────────────────────── 进了主页之后 ─────────────────────────
def _reason(db: Session, lead: Lead) -> str:
    from .models import Item

    item = db.get(Item, lead.item_id) if lead.item_id else None
    where = f"在《{(item.title or '')[:30]}》下" if item is not None and item.title else ""
    return f"养号互动：对方{where}评论「{(lead.content or '')[:40]}」"[:200]


def _enqueue(db: Session, kind: str, account: PlatformAccount, payload: dict[str, Any], lead: Lead, run_after: datetime) -> bool:
    try:
        enqueue(db, kind=kind, account=account, payload=payload, ref_type="lead", ref_id=lead.id, run_after=run_after)
    except AppError:
        return False
    return True


def after_visit(db: Session, job: Job, result: dict[str, Any]) -> None:
    """养号进完主页：挑最近的一条作品，按设置安排点赞、评论、关注。"""
    lead = db.get(Lead, job.ref_id) if job.ref_id else None
    account = db.get(PlatformAccount, job.account_id) if job.account_id else None
    if lead is None or account is None or lead.nurture_state != consts.NURTURE_VISITING:
        return
    now = utcnow()
    posts = [raw for raw in result.get("items") or [] if isinstance(raw, dict) and (raw.get("url") or raw.get("platform_item_id"))]
    if not posts:
        _skip(lead, "对方主页没有公开的作品", now)
        return
    if account.state != consts.ACCOUNT_ACTIVE:
        release(lead)
        return
    opts = options_of(db.get(Campaign, lead.campaign_id))
    actions = opts["nurture_actions"]
    start_at, end_at = engage_window(opts, now)
    if start_at is not None or end_at is not None:
        dated = [(p, parse_date_boundary(p.get("published_at"))) for p in posts]
        in_range = [p for p, dt in dated if dt is None or in_time_window(dt, start_at, end_at)]
        if not in_range:
            _skip(lead, "对方在指定时间内没有发布作品", now)
            return
        posts = in_range
    post = posts[0]
    title = str(post.get("title") or post.get("content") or "")[:120]
    reason = _reason(db, lead)
    arranged: list[str] = []
    delay = random.randint(4, 15)
    if "like" in actions and _room(db, account, "like", now) > 0:
        if _enqueue(db, consts.KIND_LIKE, account, {"item": post, "reason": reason, "lead_id": lead.id}, lead, now + timedelta(seconds=delay)):
            arranged.append("点赞")
            delay += random.randint(20, 60)
    if "comment" in actions and _room(db, account, "comment", now) > 0:
        action = _draft_comment(db, lead, account, post, title, reason, now)
        if action is not None:
            arranged.append("评论等你确认" if action.state == consts.ACTION_DRAFT else "评论")
    if "follow" in actions and _room(db, account, "follow", now) > 0:
        if _enqueue(db, consts.KIND_FOLLOW, account, {"user": user_payload(lead), "reason": reason, "lead_id": lead.id}, lead, now + timedelta(seconds=delay)):
            arranged.append("关注")
    lead.nurture_at = now
    if not arranged:
        _skip(lead, "进了主页，但这个养号今天的互动次数用完了，或者动作没有授权", now)
        return
    lead.nurture_state = consts.NURTURE_ENGAGING
    lead.nurture_note = (f"进了主页，《{title[:30]}》：" + "、".join(arranged))[:200]


def _draft_comment(db: Session, lead: Lead, account: PlatformAccount, post: dict[str, Any], title: str, reason: str, now: datetime) -> OutreachAction | None:
    """在对方的作品下面留一句：AI 起草，养号的评论授权是「先给我看」就进待确认，否则直接排队发。"""
    from .phase2_service import product_brief

    url = str(post.get("url") or "")[:500]
    product = db.get(Product, lead.product_id) if lead.product_id else None
    if not url or product is None:
        return None
    taken = db.scalar(
        select(OutreachAction.id).where(
            OutreachAction.workspace_id == lead.workspace_id,
            OutreachAction.platform == lead.platform,
            OutreachAction.target_uid == lead.platform_uid,
            OutreachAction.kind == consts.ACTION_KIND_COMMENT,
            OutreachAction.origin == consts.ORIGIN_OUTREACH,
            OutreachAction.state.in_(consts.ACTION_ONCE_STATES),
        ).limit(1)
    )
    if taken:
        return None
    try:
        aiquota.ensure(db, lead.workspace_id, consts.AI_UNITS_DRAFT)
        draft = draft_message(
            aiquota.llm_config(db),
            product_brief(product),
            platform=lead.platform,
            kind=consts.ACTION_KIND_COMMENT,
            comment_text=str(post.get("content") or title)[:300],
            nickname=lead.nickname or "",
            item_title=title,
            source="post",
            risk=risk_words_for(site.get(db, "risk_words"), lead.platform, consts.ACTION_KIND_COMMENT),
            workflow_instruction=COMMENT_HINT,
        )
    except (AppError, AiError) as exc:
        log.warning("线索 %s 的养号评论没有起草出来: %s", lead.id, exc.__class__.__name__)
        return None
    aiquota.charge(db, lead.workspace_id, consts.AI_UNITS_DRAFT, draft.usage)
    auto = grants_of(db, account)["comment"]["mode"] == consts.MODE_AUTO and draft.check.ok
    action = OutreachAction(
        workspace_id=lead.workspace_id,
        campaign_id=lead.campaign_id,
        account_id=account.id,
        platform=lead.platform,
        kind=consts.ACTION_KIND_COMMENT,
        origin=consts.ORIGIN_OUTREACH,
        target_uid=lead.platform_uid,
        target_name=lead.nickname,
        target={"title": title, "author": lead.nickname or "", "url": url, "reason": reason, "lead_id": lead.id, "nurture": True},
        text=draft.text,
        state=consts.ACTION_APPROVED if auto else consts.ACTION_DRAFT,
        check_result={"ok": draft.check.ok, "hits": [hit.__dict__ for hit in draft.check.hits]},
        ai={"model": draft.model, "units": consts.AI_UNITS_DRAFT},
        approved_at=now if auto else None,
    )
    try:
        with db.begin_nested():
            db.add(action)
            db.flush()
    except IntegrityError:
        return None
    if not auto:
        sync_action_activity(db, action, consts.ACTIVITY_PENDING)
    return action


# ───────────────────────── 收尾 ─────────────────────────
def _comment_of(db: Session, lead: Lead) -> OutreachAction | None:
    rows = db.scalars(
        select(OutreachAction)
        .where(
            OutreachAction.workspace_id == lead.workspace_id,
            OutreachAction.platform == lead.platform,
            OutreachAction.target_uid == lead.platform_uid,
            OutreachAction.kind == consts.ACTION_KIND_COMMENT,
            OutreachAction.lead_id.is_(None),
        )
        .order_by(OutreachAction.id.desc())
    ).all()
    return next((row for row in rows if isinstance(row.target, dict) and row.target.get("lead_id") == lead.id), None)


def settle(db: Session, lead: Lead, now: datetime | None = None) -> None:
    """互动里的每件事都有了结果（或者被商家拿掉了）之后，把线索记成做完或没做成。还有在路上的就不动。"""
    if lead.nurture_state != consts.NURTURE_ENGAGING:
        return
    db.flush()
    jobs = db.scalars(
        select(Job).where(Job.ref_type == "lead", Job.ref_id == lead.id, Job.kind.in_((consts.KIND_LIKE, consts.KIND_FOLLOW)))
    ).all()
    comment = _comment_of(db, lead)
    if any(job.status in _OPEN_JOBS for job in jobs) or (comment is not None and comment.state in _OPEN_ACTIONS):
        return
    done = [ACTION_NAMES[job.kind] for job in jobs if job.status in (consts.JOB_DONE, consts.JOB_UNCERTAIN)]
    if comment is not None and comment.state in (consts.ACTION_SENT, consts.ACTION_UNCERTAIN):
        done.append(ACTION_NAMES["comment"])
    lead.nurture_state = consts.NURTURE_DONE if done else consts.NURTURE_SKIPPED
    lead.nurture_note = ("做了：" + "、".join(done))[:200] if done else "点赞和评论都没做成"
    lead.nurture_at = now or utcnow()


def after_engage(db: Session, job: Job) -> None:
    """养号的点赞、关注任务有了结果。"""
    lead = db.get(Lead, job.ref_id) if job.ref_id else None
    if lead is not None:
        settle(db, lead)


def after_comment(db: Session, action: OutreachAction) -> None:
    """养号的评论发出去了、失败了，或者被商家选了不发。"""
    target = action.target if isinstance(action.target, dict) else {}
    lead_id = target.get("lead_id")
    if action.lead_id or not isinstance(lead_id, int):
        return
    lead = db.get(Lead, lead_id)
    if lead is not None:
        settle(db, lead)


def release(lead: Lead) -> None:
    """放回待安排：下一轮换个养号再来。"""
    lead.nurture_state = None
    lead.nurture_account_id = None
    lead.nurture_note = None
    lead.nurture_at = None


def visit_failed(db: Session, job: Job) -> None:
    """进主页的任务没成。账号自己的问题（掉登录、风控、被取消）就放回去换个号，别的原因记成没做成。"""
    lead = db.get(Lead, job.ref_id) if job.ref_id else None
    if lead is None or lead.nurture_state != consts.NURTURE_VISITING:
        return
    if job.error_code in (consts.ERR_NEED_LOGIN, consts.ERR_CANCELLED, *consts.RISK_ERRORS):
        release(lead)
        return
    _skip(lead, job.error or "进主页没成功")


def nurture_out(db: Session, lead: Lead) -> dict[str, Any] | None:
    """线索上的养号进度；还没安排返回 None。"""
    if not lead.nurture_state:
        return None
    account = db.get(PlatformAccount, lead.nurture_account_id) if lead.nurture_account_id else None
    return {
        "state": lead.nurture_state,
        "note": lead.nurture_note,
        "at": iso(lead.nurture_at),
        "account": None if account is None else {"id": account.id, "nickname": account.nickname or account.label, "platform": account.platform},
    }


def pipeline(db: Session, workspace_id: int) -> dict[str, int]:
    """闭环的几个数：读到多少人、筛出多少初级潜在客户、养号那边各在哪一步。"""
    total = int(db.scalar(select(func.count()).select_from(Lead).where(Lead.workspace_id == workspace_id)) or 0)
    rows = db.execute(
        select(Lead.nurture_state, func.count())
        .where(Lead.workspace_id == workspace_id, Lead.status.in_(consts.LEAD_PROSPECT_STATES))
        .group_by(Lead.nurture_state)
    ).all()
    by_state = {state or "waiting": int(count) for state, count in rows}
    out = {"found": total, "prospects": sum(by_state.values()), "waiting": by_state.get("waiting", 0)}
    for state in (consts.NURTURE_VISITING, consts.NURTURE_ENGAGING, consts.NURTURE_DONE, consts.NURTURE_SKIPPED):
        out[state] = by_state.get(state, 0)
    return out
