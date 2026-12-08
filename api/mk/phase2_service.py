"""第二阶段接口、AI 与调度共用的业务函数。"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..ai import (
    AiError,
    ProductBrief,
    check_text,
    own_links_in,
    draft_message,
    risk_words_for,
)
from ..core import site
from ..core.db import utcnow
from ..core.errors import AppError
from ..core.util import iso
from ..models import WorkspaceSubscription
from ..workspaces.service import is_active
from . import aiquota, consts
from .limits import caps_today, effective_limits, used_today
from .models import Campaign, Item, Lead, OutreachAction, PlatformAccount, Product


def product_brief(product: Product) -> ProductBrief:
    """把产品模型转换为 AI 输入。"""
    return ProductBrief(
        name=product.name,
        summary=product.summary or "",
        selling_points=product.selling_points or "",
        audience=product.audience or "",
        intent_signals=product.intent_signals or "",
        exclude_signals=product.exclude_signals or "",
        faq=tuple(product.faq or ()),
        banned_words=tuple(product.banned_words or ()),
        tone=product.tone or "真诚自然",
        cta=product.cta or "",
    )


def product_out(product: Product) -> dict[str, Any]:
    return {
        "id": product.id,
        "name": product.name,
        "summary": product.summary,
        "selling_points": product.selling_points,
        "audience": product.audience,
        "intent_signals": product.intent_signals,
        "exclude_signals": product.exclude_signals,
        "faq": product.faq or [],
        "banned_words": product.banned_words or [],
        "tone": product.tone,
        "cta": product.cta,
        "archived": product.archived,
        "created_at": iso(product.created_at),
        "updated_at": iso(product.updated_at),
    }


def campaign_out(db: Session, campaign: Campaign) -> dict[str, Any]:
    product = db.get(Product, campaign.product_id)
    stats = {
        "items": db.scalar(select(Item.id).where(Item.campaign_id == campaign.id).limit(1)) and _count_items(db, campaign.id) or 0,
        "leads": _count_leads(db, campaign.id, None),
        "qualified": _count_leads(db, campaign.id, consts.LEAD_QUALIFIED),
        "contacted": _count_leads(db, campaign.id, consts.LEAD_CONTACTED),
        "replied": _count_leads(db, campaign.id, consts.LEAD_REPLIED),
    }
    return {
        "id": campaign.id,
        "name": campaign.name,
        "status": campaign.status,
        "product_id": campaign.product_id,
        "product_name": product.name if product else None,
        "platforms": campaign.platforms or [],
        "keywords": campaign.keywords or [],
        "account_ids": campaign.account_ids or [],
        "targets": campaign.targets or [],
        "actions": campaign.actions or [],
        "min_score": campaign.min_score,
        "auto_draft": campaign.auto_draft,
        "scan_interval_min": campaign.scan_interval_min,
        "max_items": campaign.max_items,
        "max_comments": campaign.max_comments,
        "comment_max_age_days": campaign.comment_max_age_days,
        "daily_lead_cap": campaign.daily_lead_cap,
        "options": _options(campaign),
        "last_scan_at": iso(campaign.last_scan_at),
        "next_scan_at": iso(campaign.next_scan_at),
        "stats": stats,
        "created_at": iso(campaign.created_at),
    }


def _options(campaign: Campaign) -> dict[str, Any]:
    from .nurture import options_of

    return options_of(campaign)


def _nurture(db: Session, lead: Lead) -> dict[str, Any] | None:
    from .nurture import nurture_out

    return nurture_out(db, lead)


def lead_out(db: Session, lead: Lead, *, detail: bool = False) -> dict[str, Any]:
    campaign = db.get(Campaign, lead.campaign_id)
    item = db.get(Item, lead.item_id)
    action = db.scalar(
        select(OutreachAction).where(OutreachAction.lead_id == lead.id).order_by(OutreachAction.id.desc()).limit(1)
    )
    out = {
        "id": lead.id,
        "campaign_id": lead.campaign_id,
        "campaign_name": campaign.name if campaign else None,
        "platform": lead.platform,
        "source": lead.source,
        "platform_uid": lead.platform_uid,
        "nickname": lead.nickname,
        "avatar_url": lead.avatar_url,
        "content": lead.content,
        "content_at": iso(lead.content_at),
        "like_count": lead.like_count,
        "ip_location": lead.ip_location,
        "score": lead.score,
        "intent": lead.intent,
        "reason": lead.reason,
        "tags": lead.tags or [],
        "status": lead.status,
        "item": None if not item else {"id": item.id, "title": item.title, "url": item.url, "author_name": item.author_name},
        "action": None if not action else {"id": action.id, "kind": action.kind, "state": action.state, "text": action.text},
        "matched": lead.matched or [],
        "nurture": _nurture(db, lead),
        "created_at": iso(lead.created_at),
    }
    if detail:
        out["actions"] = [action_out(db, row) for row in db.scalars(select(OutreachAction).where(OutreachAction.lead_id == lead.id))]
        out["conversation_id"] = None
    return out


def held_reason(db: Session, action: OutreachAction, lead: Lead | None) -> str | None:
    """已批准但先留着不发的原因。目前只有一种：time_range，它回的那条评论不在获客任务设的互动时间范围里。

    判断和派发（jobs.job_mk_dispatch）用的是同一套：只管获客号回复线索评论的动作。
    """
    if action.state != consts.ACTION_APPROVED or lead is None or not action.campaign_id:
        return None
    if action.kind != consts.ACTION_KIND_REPLY or action.conversation_id is not None:
        return None
    from .engage_order import lead_moment
    from .nurture import engage_window, options_of
    from .time_filter import in_time_window

    start_at, end_at = engage_window(options_of(db.get(Campaign, action.campaign_id)))
    return None if in_time_window(lead_moment(lead), start_at, end_at) else "time_range"


def action_out(db: Session, action: OutreachAction) -> dict[str, Any]:
    from .payloads import action_images_out

    account = db.get(PlatformAccount, action.account_id)
    lead = db.get(Lead, action.lead_id) if action.lead_id else None
    item = db.get(Item, lead.item_id) if lead else None
    return {
        "id": action.id,
        "kind": action.kind,
        "origin": action.origin,
        "platform": action.platform,
        "state": action.state,
        "text": action.text,
        "image_ids": list(action.image_ids or ()),
        "images": action_images_out(db, action),
        "check": action.check_result,
        "edited": action.edited,
        "account": None if not account else {"id": account.id, "nickname": account.nickname, "platform": account.platform},
        "lead": None if not lead else {
            "id": lead.id,
            "nickname": lead.nickname,
            "content": lead.content,
            "score": lead.score,
            "item_title": item.title if item else None,
            "item_url": item.url if item else None,
        },
        "target_name": action.target_name,
        "target": action.target if isinstance(action.target, dict) else None,
        "error_code": action.error_code,
        "error": action.error,
        # 已批准但先留着不发的原因（契约第 31.2 节），没有为 null
        "held": held_reason(db, action, lead),
        "artifact_id": action.artifact_id,
        "approved_at": iso(action.approved_at),
        "sent_at": iso(action.sent_at),
        "created_at": iso(action.created_at),
    }


def llm_config(db: Session):
    """读取 AI 配置并解密密钥。旧入口，实现只有 `aiquota.llm_config` 一份。"""
    return aiquota.llm_config(db)


def add_usage(db: Session, workspace_id: int, metric: str, value: int, *, account_id: int = 0, period: str | None = None) -> None:
    """增加 usage_counters 计数。统一走 usage.bump（原子加，不会重复插入）。"""
    from . import usage

    usage.bump(db, workspace_id, metric, value, account_id=account_id, period=period)


def check_ai_quota(db: Session, workspace_id: int, units: int) -> None:
    """旧入口：额度的算法只有 `aiquota` 一份，这里只保留原来的两种报错说法。

    与 `aiquota.ensure` 的差别仅在于：订阅无效时这里报 `subscription_required`，那边报额度不够。
    """
    sub = db.scalar(select(WorkspaceSubscription).where(WorkspaceSubscription.workspace_id == workspace_id))
    if not is_active(sub):
        raise AppError("当前工作区没有有效订阅", code="subscription_required", status=402)
    if aiquota.remaining(db, workspace_id) < units:
        raise AppError("AI 额度已用完，请升级或续费套餐", code="ai_quota_exceeded", status=402)


def engager_instruction(db: Session, workspace_id: int) -> str:
    """高级模式里获客岗位启用中的自定义要求，按流程里的先后顺序编号拼起来（带节点名，要求之间会互相引用）。"""
    from ..flow.models import Workflow
    from ..flow.nodes import SYSTEM_NODES
    from ..flow.workflow import normalize

    workflow = db.scalar(select(Workflow).where(Workflow.workspace_id == workspace_id))
    if workflow is None or not isinstance(workflow.definition, dict):
        return ""
    custom = [row for row in normalize(workflow.definition)["flows"].get("engager", {}).get("custom", []) if isinstance(row, dict)]
    ordered: list[dict[str, Any]] = []

    def visit(after: str) -> None:
        for row in custom:
            if row.get("after") == after and row not in ordered:
                ordered.append(row)
                visit(str(row.get("id")))

    for node in SYSTEM_NODES.get("engager", ()):
        visit(node["id"])
    ordered.extend(row for row in custom if row not in ordered)
    rules = [row for row in ordered if row.get("enabled") and str(row.get("instruction") or "").strip()]
    return "\n\n".join(f"{index}.【{str(row.get('name') or '').strip()}】\n{str(row['instruction']).strip()}" for index, row in enumerate(rules, 1))


def default_reply_images(db: Session, campaign_id: int | None, kind: str) -> list[int]:
    """获客设置里的「回复默认附图」：设置了、素材还在、是图片时返回 [id]，否则 []。"""
    from ..content.assets import get_asset
    from .nurture import options_of

    if kind not in consts.ACTION_IMAGE_KINDS or not campaign_id:
        return []
    campaign = db.get(Campaign, campaign_id)
    image_id = options_of(campaign).get("reply_image_id") if campaign else None
    if not image_id:
        return []
    try:
        asset = get_asset(db, campaign.workspace_id, int(image_id))
    except AppError:
        return []
    return [asset.id] if asset.kind == "image" else []


def create_draft_action(
    db: Session,
    lead: Lead,
    account: PlatformAccount,
    kind: str,
    *,
    auto: bool = False,
    workflow_instruction: str | None = None,
    replace: OutreachAction | None = None,
) -> OutreachAction:
    """为线索起草一条触达动作。这个人已经有同种触达在处理或发过时，线索记为重复，不调模型。

    - `workflow_instruction` 不给时用高级模式里获客岗位的自定义要求。
    - 回复（reply）由代码在结尾接上产品的引导话，总长不超过 60 字；设置了回复默认附图时写进 `image_ids`。
    - `replace` 是「换个写法」要换掉的那条草稿：判断是否联系过时不算它自己，也不算别的草稿，
      只算已通过及之后的；新文案写回这条草稿，附图保留它原来的（没有时用默认附图）。
    """
    if _outreach_taken(db, lead, kind, replace=replace):
        if replace is None:
            lead.status = consts.LEAD_DUPLICATE
        raise AppError("这个人已经联系过或正在联系", code="duplicate")
    if workflow_instruction is None:
        workflow_instruction = engager_instruction(db, lead.workspace_id)
    product = db.get(Product, lead.product_id)
    cfg = llm_config(db)
    risk = risk_words_for(site.get(db, "risk_words"), lead.platform, kind)
    try:
        draft = draft_message(
            cfg,
            product_brief(product),
            platform=lead.platform,
            kind=kind,
            comment_text=lead.content,
            nickname=lead.nickname or "",
            item_title=(db.get(Item, lead.item_id).title or "") if lead.item_id else "",
            source=lead.source,
            risk=risk,
            workflow_instruction=workflow_instruction,
            append_cta=kind == consts.ACTION_KIND_REPLY,
        )
    except AiError as exc:
        raise AppError(str(exc), code=getattr(exc, "code", "ai_error")) from exc
    check_ai_quota(db, lead.workspace_id, consts.AI_UNITS_DRAFT)
    add_usage(db, lead.workspace_id, "ai_units", consts.AI_UNITS_DRAFT)
    add_usage(db, lead.workspace_id, "ai_tokens_in", draft.usage.tokens_in)
    add_usage(db, lead.workspace_id, "ai_tokens_out", draft.usage.tokens_out)
    state = consts.ACTION_APPROVED if auto and draft.check.ok else consts.ACTION_DRAFT
    check = {"ok": draft.check.ok, "hits": [hit.__dict__ for hit in draft.check.hits]}
    if replace is not None:
        replace.account_id = account.id
        replace.text = draft.text
        replace.state = state
        replace.check_result = check
        replace.ai = {"model": draft.model, "units": consts.AI_UNITS_DRAFT}
        replace.edited = False
        replace.approved_at = utcnow() if state == consts.ACTION_APPROVED else None
        replace.image_ids = list(replace.image_ids or ()) or default_reply_images(db, lead.campaign_id, kind)
        db.flush()
        lead.status = consts.LEAD_QUEUED if state == consts.ACTION_APPROVED else consts.LEAD_DRAFTED
        return replace
    action = OutreachAction(
        workspace_id=lead.workspace_id,
        campaign_id=lead.campaign_id,
        lead_id=lead.id,
        account_id=account.id,
        platform=lead.platform,
        kind=kind,
        origin=consts.ORIGIN_OUTREACH,
        target_uid=lead.platform_uid,
        target_name=lead.nickname,
        text=draft.text,
        state=state,
        check_result=check,
        ai={"model": draft.model, "units": consts.AI_UNITS_DRAFT},
        approved_at=utcnow() if state == consts.ACTION_APPROVED else None,
        image_ids=default_reply_images(db, lead.campaign_id, kind),
    )
    try:
        with db.begin_nested():
            db.add(action)
            db.flush()
    except IntegrityError as exc:
        lead.status = consts.LEAD_DUPLICATE
        raise AppError("这个人已经联系过或正在联系", code="duplicate") from exc
    lead.status = consts.LEAD_QUEUED if state == consts.ACTION_APPROVED else consts.LEAD_DRAFTED
    return action


def _outreach_taken(db: Session, lead: Lead, kind: str, *, replace: OutreachAction | None = None) -> bool:
    states = consts.ACTION_ONCE_STATES
    stmt = select(OutreachAction.id).where(
        OutreachAction.workspace_id == lead.workspace_id,
        OutreachAction.platform == lead.platform,
        OutreachAction.target_uid == lead.platform_uid,
        OutreachAction.kind == kind,
        OutreachAction.origin == consts.ORIGIN_OUTREACH,
    )
    if replace is not None:
        states = tuple(state for state in states if state != consts.ACTION_DRAFT)
        stmt = stmt.where(OutreachAction.id != replace.id)
    return bool(db.scalar(stmt.where(OutreachAction.state.in_(states)).limit(1)))


def validate_text(
    text: str, *, platform: str, kind: str, banned_words: list[str] | None = None, own_links: tuple[str, ...] = ()
) -> dict[str, Any]:
    check = check_text(
        text, platform=platform, kind=kind, banned_words=banned_words or [], risk=risk_words_for({}, platform, kind), own_links=own_links
    )
    return {"ok": check.ok, "hits": [hit.__dict__ for hit in check.hits]}


def reply_own_links(db: Session, action: OutreachAction) -> tuple[str, ...]:
    """这条获客回复所属产品的引导话里，商家自己写的网址：检查时放行、只记提醒（契约第 12.7 节）。别的动作一律没有。"""
    if action.kind != consts.ACTION_KIND_REPLY or not action.campaign_id:
        return ()
    campaign = db.get(Campaign, action.campaign_id)
    product = db.get(Product, campaign.product_id) if campaign and campaign.product_id else None
    return own_links_in(product.cta or "") if product else ()


def active_subscription(db: Session, workspace_id: int) -> bool:
    sub = db.scalar(select(WorkspaceSubscription).where(WorkspaceSubscription.workspace_id == workspace_id))
    return is_active(sub)


def can_dispatch(db: Session, account: PlatformAccount, kind: str, now: datetime) -> bool:
    limits = effective_limits(db, account)
    used = used_today(db, account, now)
    caps = caps_today(db, account, now)
    metric = {"reply": "reply", "comment": "comment", "dm": "dm"}[kind]
    has_capacity = used[metric] < caps[metric]
    gap_valid = limits["max_gap_s"] >= limits["min_gap_s"]
    time_ready = account.next_action_at is None or account.next_action_at <= now
    return has_capacity and gap_valid and time_ready


def _count_items(db: Session, campaign_id: int) -> int:
    from sqlalchemy import func

    return db.scalar(select(func.count()).select_from(Item).where(Item.campaign_id == campaign_id)) or 0


def _count_leads(db: Session, campaign_id: int, status: str | None) -> int:
    from sqlalchemy import func

    stmt = select(func.count()).select_from(Lead).where(Lead.campaign_id == campaign_id)
    if status:
        stmt = stmt.where(Lead.status == status)
    return db.scalar(stmt) or 0
