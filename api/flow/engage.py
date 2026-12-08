"""工作流与获客产品档案、任务的联动。"""

from __future__ import annotations

from datetime import datetime
from typing import Any
from urllib.parse import urlsplit

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core.db import utcnow
from ..mk import consts as mk_consts
from ..mk import platforms
from ..mk.models import Campaign, PlatformAccount, Product
from ..mk.nurture import clean_options
from . import consts
from .models import BrandProfile, Workflow

# 商家没填「回复结尾引导话」时用的引导话
DEFAULT_CTA = "欢迎把你的情况发来，一起看看是否合适"
REPLY_CTA_MAX = 30
# 每条内容读几条评论：0 = 按页翻到底读完全部，否则 20–1000
MAX_COMMENTS_MIN = 20
MAX_COMMENTS_MAX = 1000
# 每个关键词（每个对标账号）每轮取几条内容
MAX_ITEMS_MAX = 1000
# 只要最近多少天的评论：0 = 不限
COMMENT_AGE_MAX = 365
# 老的工作流定义里没有、以前只能从获客任务接口改的几项
CAMPAIGN_SEEDED = ("max_items", "comment_max_age_days")


def valid_max_comments(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and (value == 0 or MAX_COMMENTS_MIN <= value <= MAX_COMMENTS_MAX)


def valid_max_items(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and 1 <= value <= MAX_ITEMS_MAX


def valid_comment_age(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= COMMENT_AGE_MAX


def _profile(db: Session, workspace_id: int) -> BrandProfile | None:
    return db.scalar(select(BrandProfile).where(BrandProfile.workspace_id == workspace_id))


def _name(profile: BrandProfile | None) -> str:
    if profile and profile.brand_name:
        return profile.brand_name[:60]
    industry = profile.industry if profile else ""
    offering = profile.offering if profile else ""
    return (industry + offering)[:60] or "我的产品"


def _keywords(stage: dict[str, Any], profile: BrandProfile | None) -> list[str]:
    configured = [str(item)[:30] for item in stage.get("keywords", []) if str(item).strip()]
    if configured:
        return list(dict.fromkeys(configured))[:20]
    values = []
    if profile and profile.offering:
        values.extend([profile.offering[:25], f"{profile.offering[:20]}推荐", f"{profile.offering[:20]}怎么选"])
    return list(dict.fromkeys(values))[:20]


def engage_accounts(db: Session, workspace_id: int) -> list[PlatformAccount]:
    """获客用的账号：用途是「获客」或「都做」、状态正常、平台现在开放了取评论的那些，按 id 升序。

    跟发布账号互不相干；关键词搜索、读对标账号再各自按平台能力挑。
    """
    switch = platforms.switches(db)
    rows = db.scalars(
        select(PlatformAccount)
        .where(
            PlatformAccount.workspace_id == workspace_id,
            PlatformAccount.state == mk_consts.ACCOUNT_ACTIVE,
            PlatformAccount.purpose.in_(mk_consts.SCOUT_PURPOSES),
        )
        .order_by(PlatformAccount.id)
    ).all()
    return [account for account in rows if "comments" in platforms.capabilities(db, account.platform, switch=switch)]


def benchmarks(raw: Any) -> list[dict[str, str]]:
    """对标账号配置清洗：只留认得出平台的主页链接，同一链接只留一个，最多 20 个。"""
    out: list[dict[str, str]] = []
    seen: set[str] = set()
    for entry in raw if isinstance(raw, list) else []:
        if not isinstance(entry, dict):
            continue
        url = str(entry.get("url") or "").strip()[:500]
        platform = platform_of(url)
        if not platform or url in seen:
            continue
        seen.add(url)
        out.append({"platform": platform, "url": url, "name": str(entry.get("name") or "").strip()[:30]})
        if len(out) >= 20:
            break
    return out


def platform_of(url: str) -> str:
    """主页链接属于哪个平台；认不出返回空串。短链（xhslink.com、v.douyin.com）也算。"""
    try:
        parts = urlsplit(url)
    except ValueError:
        return ""
    if parts.scheme not in ("http", "https"):
        return ""
    host = (parts.hostname or "").lower()
    if host == "xiaohongshu.com" or host.endswith(".xiaohongshu.com") or host == "xhslink.com" or host.endswith(".xhslink.com"):
        return "xhs"
    if host == "douyin.com" or host.endswith(".douyin.com") or host == "iesdouyin.com" or host.endswith(".iesdouyin.com"):
        return "douyin"
    return ""


def campaign_of(db: Session, workspace_id: int) -> Campaign | None:
    """工作流对应的获客任务：定位绑定的产品下的那个，找不到就取这个工作区的第一个。"""
    profile = _profile(db, workspace_id)
    if profile and profile.product_id:
        row = db.scalar(select(Campaign).where(Campaign.workspace_id == workspace_id, Campaign.product_id == profile.product_id).order_by(Campaign.id))
        if row is not None:
            return row
    return db.scalar(select(Campaign).where(Campaign.workspace_id == workspace_id).order_by(Campaign.id))


def with_campaign_values(db: Session, workspace_id: int, definition: Any) -> Any:
    """定义里还没有 CAMPAIGN_SEEDED 这几项时，用获客任务现在的值补上，免得一保存就被默认值盖掉。不改传进来的对象。"""
    if not isinstance(definition, dict):
        return definition
    stages = definition.get("stages") if isinstance(definition.get("stages"), list) else []
    index = next((i for i, stage in enumerate(stages) if isinstance(stage, dict) and stage.get("type") == "engage"), None)
    if index is None or all(key in stages[index] for key in CAMPAIGN_SEEDED):
        return definition
    campaign = campaign_of(db, workspace_id)
    if campaign is None:
        return definition
    engage = dict(stages[index])
    for key in CAMPAIGN_SEEDED:
        if key not in engage and getattr(campaign, key) is not None:
            engage[key] = getattr(campaign, key)
    out = dict(definition)
    out["stages"] = [engage if i == index else stage for i, stage in enumerate(stages)]
    return out


def resync(db: Session, workspace_id: int) -> None:
    """账号能不能获客变了（改用途、登录成功、移除）之后，把获客任务里的账号跟着更新；还没有工作流就不动。"""
    from ..models import Workspace

    workflow = db.scalar(select(Workflow).where(Workflow.workspace_id == workspace_id))
    workspace = db.get(Workspace, workspace_id)
    if workflow is not None and workspace is not None:
        sync(db, workspace, workflow)


def sync(db: Session, workspace: Any, workflow: Workflow, now: datetime | None = None) -> Campaign | None:
    """按工作流配置同步产品档案和获客任务，不调用模型。"""
    profile = _profile(db, workspace.id)
    definition = workflow.definition or {}
    stages = {item.get("type"): item for item in definition.get("stages", []) if isinstance(item, dict)}
    engage = stages.get("engage", {})
    publish = stages.get("publish", {})
    brand_name = _name(profile)
    product = db.get(Product, profile.product_id) if profile and profile.product_id else None
    if product is None:
        product = db.scalar(select(Product).where(Product.workspace_id == workspace.id, Product.archived.is_(False)).order_by(Product.id))
    if product is None:
        product = Product(workspace_id=workspace.id, name=brand_name)
        db.add(product)
    product.name = brand_name[:60]
    product.summary = (profile.offering if profile else "")[:200]
    product.selling_points = (profile.selling_points if profile else "")
    product.audience = (profile.audience if profile else "")
    product.tone = (profile.tone if profile and profile.tone else "真诚自然")[:40]
    product.intent_signals = "主动询价、想了解价格、询问适用场景"
    product.exclude_signals = "无明确需求、广告推广、与产品无关"
    product.cta = str(engage.get("reply_cta") or "").strip()[:REPLY_CTA_MAX] or DEFAULT_CTA
    if profile:
        profile.product_id = product.id
    db.flush()
    campaign = db.scalar(select(Campaign).where(Campaign.workspace_id == workspace.id, Campaign.product_id == product.id).order_by(Campaign.id))
    if campaign is None:
        campaign = Campaign(workspace_id=workspace.id, product_id=product.id, name=f"{brand_name[:45]} 找客户")
        db.add(campaign)
    campaign.name = f"{brand_name[:45]} 找客户"
    campaign.keywords = _keywords(engage, profile)
    campaign.actions = [item for item in engage.get("actions", ["reply"]) if item in ("reply", "dm")] or ["reply"]
    campaign.min_score = int(engage.get("min_score", 60) or 60)
    # 契约第 30.2 节：获客号回不回复、评论怎么筛、要不要交给养号，都跟着岗位设置走
    campaign.auto_draft = engage.get("scout_reply") is True
    campaign.max_comments = engage["max_comments"] if valid_max_comments(engage.get("max_comments")) else 100
    # 还没存过这两项的老定义（resync 直接读库里的定义）不动任务上现有的值
    if valid_max_items(engage.get("max_items")):
        campaign.max_items = engage["max_items"]
    if valid_comment_age(engage.get("comment_max_age_days")):
        campaign.comment_max_age_days = engage["comment_max_age_days"]
    campaign.options = clean_options(
        {
            "comment_keywords": engage.get("comment_keywords"),
            "ai_filter": engage.get("ai_filter"),
            "nurture_enabled": engage.get("nurture_enabled"),
            "nurture_actions": engage.get("nurture_actions"),
            "reply_image_id": engage.get("reply_image_id"),
            "engage_time_range": engage.get("engage_time_range"),
            "engage_date_from": engage.get("engage_date_from"),
            "engage_date_to": engage.get("engage_date_to"),
            "engage_order": engage.get("engage_order"),
        }
    )
    campaign.benchmarks = benchmarks(engage.get("benchmarks"))
    usable = engage_accounts(db, workspace.id)
    campaign.platforms = list(dict.fromkeys(account.platform for account in usable))
    campaign.account_ids = [account.id for account in usable]
    if workflow.status != consts.WORKFLOW_ACTIVE or not bool(engage.get("enabled")):
        campaign.status = mk_consts.CAMPAIGN_PAUSED if hasattr(mk_consts, "CAMPAIGN_PAUSED") else "paused"
        campaign.next_scan_at = None
    elif usable:
        campaign.status = mk_consts.CAMPAIGN_ACTIVE if hasattr(mk_consts, "CAMPAIGN_ACTIVE") else "active"
        campaign.next_scan_at = now or utcnow()
    else:
        campaign.status = mk_consts.CAMPAIGN_DRAFT if hasattr(mk_consts, "CAMPAIGN_DRAFT") else "draft"
        campaign.next_scan_at = None
    if profile:
        profile.product_id = product.id
    db.flush()
    return campaign
