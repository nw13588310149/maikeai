"""对标账号看完之后，按商家定位到全网再搜一轮。

搜索词不另调模型：用获客任务里已经定下的关键词，再从品牌定位和产品档案里抽出短词。
品牌定位就是访谈时记下的「对这家店的了解」。
"""

from __future__ import annotations

import random
import re
from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..core.db import utcnow
from ..flow.models import BrandProfile
from . import consts, platforms
from .models import Campaign, Item, Job, PlatformAccount, Product, Runner
from .phase2_service import active_subscription
from .queue import enqueue
from .utils import is_runner_online

_SPLIT = re.compile(r"[\s,，。！？；;、|/\n]+")
_EXTRA_MAX = 6
_LOOKBACK = timedelta(hours=6)
_OPEN = (consts.JOB_QUEUED, consts.JOB_LEASED)


def configured_queries(campaign: Campaign) -> list[str]:
    """任务里填的关键词，去重，最多 20 个。"""
    out: list[str] = []
    for item in campaign.keywords or []:
        text = str(item).strip()[:30]
        if text and text not in out:
            out.append(text)
        if len(out) >= 20:
            break
    return out


def _bits(text: str) -> list[str]:
    out: list[str] = []
    for part in _SPLIT.split(text or ""):
        part = part.strip()
        if 2 <= len(part) <= 20 and part not in out:
            out.append(part)
    return out


def _region(text: str) -> str:
    text = "".join((text or "").split())[:12]
    if text.endswith(("省", "市")) and len(text) > 2:
        return text[:-1]
    return text


def extra_queries(profile: BrandProfile | None, product: Product | None, skip: set[str]) -> list[str]:
    """从卖什么、卖给谁、卖点、行业里抽短词。填了城市就加在「卖什么」前面。最多 6 个。"""
    offering = (profile.offering if profile and profile.offering else "") or (product.summary if product and product.summary else "")
    audience = (profile.audience if profile and profile.audience else "") or (product.audience if product and product.audience else "")
    points = (profile.selling_points if profile and profile.selling_points else "") or (product.selling_points if product and product.selling_points else "")
    industry = profile.industry if profile and profile.industry else ""
    region = _region(profile.region if profile else "")
    brand = ((profile.brand_name if profile else "") or (product.name if product else "") or "").strip()
    out: list[str] = []
    seen = set(skip)

    def add(text: str) -> None:
        word = "".join(text.split())[:30]
        if len(out) >= _EXTRA_MAX or len(word) < 2 or word in seen or word == brand:
            return
        seen.add(word)
        out.append(word)

    offer_bits = _bits(offering)
    if region and offer_bits and region not in offer_bits[0]:
        add(region + offer_bits[0])
    for bit in offer_bits[:3]:
        add(bit)
    for bit in _bits(audience)[:2]:
        add(bit)
    for bit in _bits(points)[:2]:
        add(bit)
    for bit in _bits(industry)[:1]:
        add(bit)
    return out


def wider_queries(db: Session, campaign: Campaign) -> list[str]:
    """全网这一轮要搜的词：已有关键词在前，定位里抽出的短词在后。一个短词都没有时，用产品名兜底。"""
    base = configured_queries(campaign)
    profile = db.scalar(select(BrandProfile).where(BrandProfile.workspace_id == campaign.workspace_id))
    product = db.get(Product, campaign.product_id)
    extras = extra_queries(profile, product, set(base))
    if not base and not extras:
        name = (product.name if product and product.name else "").strip()[:20]
        if len(name) >= 2:
            return [name]
    return base + extras


def _searchers(db: Session, campaign: Campaign) -> list[PlatformAccount]:
    found: list[PlatformAccount] = []
    for account_id in campaign.account_ids or []:
        account = db.get(PlatformAccount, account_id)
        if not account or account.state != consts.ACCOUNT_ACTIVE:
            continue
        runner = db.get(Runner, account.runner_id) if account.runner_id else None
        if not is_runner_online(runner):
            continue
        if platforms.has_capability(db, account.platform, "search"):
            found.append(account)
    return found


def next_sort(db: Session, campaign: Campaign) -> str:
    """这一轮搜索用哪种排序：跟上一轮搜索换着来。"""
    last = db.scalar(
        select(Job.payload)
        .where(Job.kind == consts.KIND_SEARCH, Job.ref_type == "campaign", Job.ref_id == campaign.id)
        .order_by(Job.id.desc())
        .limit(1)
    )
    previous = str((last or {}).get("sort") or "")
    if previous not in consts.SEARCH_SORTS:
        return consts.SEARCH_SORTS[0]
    return consts.SEARCH_SORTS[(consts.SEARCH_SORTS.index(previous) + 1) % len(consts.SEARCH_SORTS)]


def enqueue_searches(
    db: Session,
    campaign: Campaign,
    searchers: list[PlatformAccount],
    queries: list[str],
    now: datetime,
    wave: str,
    sort: str = "general",
) -> int:
    """把搜索词轮流分给能搜索的获客号。同一个词同一轮只排一次。刚碰到风控、还在冷却的号不派。"""
    searchers = [account for account in searchers if not risk_cooling(db, account.id, now)]
    if not searchers:
        return 0
    count = 0
    start = now
    for index, keyword in enumerate(queries):
        if index:
            start += timedelta(seconds=random.randint(*consts.SEARCH_GAP_SECONDS))
        account = searchers[index % len(searchers)]
        if account.runner_id is None:
            continue
        key = f"scan:{campaign.id}:{account.platform}:{keyword}:{wave}"
        try:
            with db.begin_nested():
                if db.scalar(select(Job.id).where(Job.dedupe_key == key)):
                    continue
                enqueue(
                    db,
                    kind=consts.KIND_SEARCH,
                    account=account,
                    payload={"campaign_id": campaign.id, "keyword": keyword, "limit": campaign.max_items, "sort": sort},
                    ref_type="campaign",
                    ref_id=campaign.id,
                    run_after=start,
                    dedupe_key=key,
                )
            count += 1
        except IntegrityError:
            continue
    return count


def _wave_open(db: Session, campaign_id: int, wave: str) -> bool:
    rows = db.scalars(
        select(Job).where(
            Job.kind == consts.KIND_USER_POSTS,
            Job.ref_type == "campaign",
            Job.ref_id == campaign_id,
            Job.status.in_(_OPEN),
        )
    ).all()
    return any(str((row.payload or {}).get("wave") or "") == wave for row in rows)


def ready_for_next_round(db: Session, campaign: Campaign, now: datetime) -> bool:
    """上一轮读完、歇够了、而且上一轮搜到过新内容：可以不等扫描间隔，接着下一轮。

    「歇够」从上一轮最后一次读页面结束算起，不是从上一轮开始算：一轮要搜十来分钟到半小时，
    从开始算的话刚读完就接着搜，一小时里连搜几轮会招来验证码。
    上一轮一条新内容都没搜到（被限流、搜不出东西）时不提前开，免得空搜一轮接一轮招来验证码。
    """
    if campaign.last_scan_at is None or campaign.last_scan_at > now - timedelta(minutes=consts.SCAN_REST_MINUTES):
        return False
    account_ids = [int(item) for item in campaign.account_ids or []]
    if not account_ids:
        return False
    reading = db.scalar(
        select(Job.id)
        .where(Job.account_id.in_(account_ids), Job.kind.in_(consts.SCAN_READ_KINDS), Job.status.in_(_OPEN))
        .limit(1)
    )
    if reading:
        return False
    last_read = db.scalar(
        select(func.max(Job.finished_at)).where(Job.account_id.in_(account_ids), Job.kind.in_(consts.SCAN_READ_KINDS))
    )
    if last_read is not None and last_read > now - timedelta(minutes=consts.SCAN_REST_MINUTES):
        return False
    fresh = db.scalar(select(Item.id).where(Item.campaign_id == campaign.id, Item.found_at >= campaign.last_scan_at).limit(1))
    return fresh is not None


def risk_cooling(db: Session, account_id: int, now: datetime) -> bool:
    """这个号最近几个小时碰到过验证码、频繁、受限：先别再搜、别再读评论。

    看的是任务记录而不是账号状态：重新扫码登录会把账号改回正常，但平台那边的风控没这么快解除。
    """
    since = now - timedelta(hours=consts.RISK_COOLDOWN_HOURS)
    return db.scalar(
        select(Job.id)
        .where(Job.account_id == account_id, Job.error_code.in_(consts.RISK_ERRORS), Job.finished_at >= since)
        .limit(1)
    ) is not None


def follow_benchmark(db: Session, job: Job, now: datetime | None = None) -> int:
    """一条对标任务有了终态。这一轮对标都结束了，就按商家定位去全网搜。"""
    if job.kind != consts.KIND_USER_POSTS or job.ref_type != "campaign" or not job.ref_id:
        return 0
    if job.status in _OPEN:
        return 0
    wave = str((job.payload or {}).get("wave") or "")
    if not wave:
        return 0
    campaign = db.get(Campaign, job.ref_id)
    if not campaign or campaign.status != "active" or not active_subscription(db, campaign.workspace_id):
        return 0
    # 会话关掉了自动刷新：不先落库的话，这条刚改成终态的任务查出来还是「进行中」
    db.flush()
    if _wave_open(db, campaign.id, wave):
        return 0
    sort = str((job.payload or {}).get("sort") or consts.SEARCH_SORTS[0])
    return enqueue_searches(db, campaign, _searchers(db, campaign), wider_queries(db, campaign), now or utcnow(), wave, sort)


def catch_up_wide_search(db: Session, now: datetime) -> int:
    """对标任务已经结束、全网搜索却没排上时补一次。两台电脑同时交结果时，两边都可能看见对方还没结束。"""
    rows = db.scalars(
        select(Job)
        .where(
            Job.kind == consts.KIND_USER_POSTS,
            Job.ref_type == "campaign",
            Job.finished_at >= now - _LOOKBACK,
            Job.status.notin_(_OPEN),
        )
        .order_by(Job.id.desc())
        .limit(200)
    ).all()
    seen: set[tuple[int, str]] = set()
    count = 0
    for job in rows:
        wave = str((job.payload or {}).get("wave") or "")
        key = (int(job.ref_id or 0), wave)
        if not wave or key in seen:
            continue
        seen.add(key)
        count += follow_benchmark(db, job, now)
    return count
