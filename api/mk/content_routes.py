"""第二阶段商家端接口。"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import false, func, or_, select
from sqlalchemy.orm import Session

from ..ai import draft_product_profile, suggest_keywords
from ..core.db import get_db, utcnow
from ..core.errors import AppError, NotFound
from ..core.util import iso
from ..models import Workspace
from ..workspaces.deps import current_workspace
from ..workspaces.service import require_active
from . import consts, nurture
from .places import location_needles
from .time_filter import resolve_time_window
from .browse import regenerate_browse_comment
from .grants import sync_action_activity
from .models import BlacklistEntry, Campaign, Lead, OutreachAction, PlatformAccount, Product, Runner, UsageCounter
from .utils import is_runner_online
from .payloads import resolve_image_ids
from .phase2_service import (
    action_out,
    add_usage,
    campaign_out,
    check_ai_quota,
    create_draft_action,
    lead_out,
    llm_config,
    product_brief,
    product_out,
    reply_own_links,
    validate_text,
)

router = APIRouter(prefix="/api/v1", tags=["marketing-content"])


class ProductIn(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    summary: str | None = Field(default="", max_length=200)
    selling_points: str | None = ""
    audience: str | None = ""
    intent_signals: str | None = ""
    exclude_signals: str | None = ""
    faq: list[dict[str, str]] = []
    banned_words: list[str] = []
    tone: str = Field(default="真诚自然", max_length=40)
    cta: str | None = Field(default="", max_length=200)


class CampaignIn(BaseModel):
    product_id: int
    name: str = Field(min_length=1, max_length=60)
    platforms: list[str] = []
    keywords: list[str] = []
    account_ids: list[int] = []
    targets: list[str] = ["comment", "post"]
    actions: list[str] = ["reply"]
    min_score: int = Field(default=60, ge=0, le=100)
    auto_draft: bool = True
    scan_interval_min: int = Field(default=180, ge=30)
    max_items: int = Field(default=10, ge=1, le=1000)
    max_comments: int = Field(default=50, ge=0, le=1000)             # 0 = 读完全部
    comment_max_age_days: int = Field(default=30, ge=0, le=365)      # 0 = 不限
    daily_lead_cap: int = Field(default=200, ge=1, le=10000)


class DraftProductIn(BaseModel):
    name: str
    summary: str = ""


class ActionTextIn(BaseModel):
    """改待确认回复：文案和附图至少有一样；附图只对评论/回复生效。"""

    text: str | None = Field(default=None, max_length=500)
    image_ids: list[int] | None = Field(default=None, max_length=4)


# 这几种失败再发也没用：平台拒绝了这段话、对方的内容或评论已经没了、对方关了评论或私信
NO_RESEND_ERRORS = ("rejected", "target_gone", "not_allowed")


class BatchIn(BaseModel):
    ids: list[int]
    op: str
    force: bool = False


class ResolveIn(BaseModel):
    result: str


class BlacklistIn(BaseModel):
    platform: str | None = None
    platform_uid: str | None = None
    keyword: str | None = None
    note: str | None = Field(default=None, max_length=200)


@router.get("/overview")
def overview(ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)) -> dict[str, Any]:
    today = (utcnow() + timedelta(hours=8)).strftime("%Y-%m-%d")
    total_accounts = db.scalar(
        select(func.count()).select_from(PlatformAccount).where(PlatformAccount.workspace_id == ws.id)
    ) or 0
    qualified_count = db.scalar(
        select(func.count()).select_from(Lead).where(Lead.workspace_id == ws.id, Lead.status == consts.LEAD_QUALIFIED)
    ) or 0
    draft_count = db.scalar(
        select(func.count()).select_from(OutreachAction).where(
            OutreachAction.workspace_id == ws.id,
            OutreachAction.state == consts.ACTION_DRAFT,
        )
    ) or 0
    uncertain_count = db.scalar(
        select(func.count()).select_from(OutreachAction).where(
            OutreachAction.workspace_id == ws.id,
            OutreachAction.state == consts.ACTION_UNCERTAIN,
        )
    ) or 0
    failed_count = db.scalar(
        select(func.count()).select_from(OutreachAction).where(
            OutreachAction.workspace_id == ws.id,
            OutreachAction.state == consts.ACTION_FAILED,
        )
    ) or 0
    return {
        "today": {
            "leads": _usage(db, ws.id, today, "leads"),
            "qualified": qualified_count,
            "drafts_pending": draft_count,
            "sent": _usage(db, ws.id, today, "sent"),
            "uncertain": uncertain_count,
            "failed": failed_count,
            "replies": _usage(db, ws.id, today, "replies"),
        },
        "accounts": {
            "total": total_accounts,
            "active": _account_state_count(db, ws.id, consts.ACCOUNT_ACTIVE),
            "need_login": _account_state_count(db, ws.id, consts.ACCOUNT_NEED_LOGIN),
            "risk_paused": _account_state_count(db, ws.id, consts.ACCOUNT_RISK_PAUSED),
        },
        "runners": _runner_counts(db, ws.id),
        "trend": [{"day": (_cn_day_offset(i)), "leads": 0, "sent": 0, "replies": 0} for i in range(6, -1, -1)],
    }


@router.get("/usage")
def usage(ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)) -> dict[str, Any]:
    month = (utcnow() + timedelta(hours=8)).strftime("%Y-%m")
    return {
        "ai": {"quota": 0, "used": _usage(db, ws.id, month, "ai_units"), "period": month},
        "daily": [{"day": _cn_day_offset(i), "reply": 0, "comment": 0, "dm": 0, "leads": 0} for i in range(13, -1, -1)],
    }


@router.get("/products")
def products(ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    rows = db.scalars(select(Product).where(Product.workspace_id == ws.id).order_by(Product.id.desc())).all()
    return [product_out(row) for row in rows]


@router.post("/products")
def create_product(body: ProductIn, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)) -> dict:
    require_active(db, ws)
    row = Product(workspace_id=ws.id, **body.model_dump())
    db.add(row)
    db.commit()
    return product_out(row)


@router.post("/products/ai-draft")
def ai_draft_product(body: DraftProductIn, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)) -> dict:
    require_active(db, ws)
    check_ai_quota(db, ws.id, consts.AI_UNITS_PROFILE)
    try:
        data, usage, _ = draft_product_profile(llm_config(db), body.name, body.summary)
    except Exception as exc:
        raise AppError(str(exc), code=getattr(exc, "code", "ai_error")) from exc
    add_usage(db, ws.id, "ai_units", consts.AI_UNITS_PROFILE)
    add_usage(db, ws.id, "ai_tokens_in", usage.tokens_in)
    add_usage(db, ws.id, "ai_tokens_out", usage.tokens_out)
    db.commit()
    return data


@router.get("/products/{product_id}")
def product_detail(product_id: int, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)) -> dict:
    return product_out(_product(db, ws.id, product_id))


@router.put("/products/{product_id}")
def update_product(product_id: int, body: ProductIn, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)) -> dict:
    require_active(db, ws)
    row = _product(db, ws.id, product_id)
    for key, value in body.model_dump().items():
        setattr(row, key, value)
    db.commit()
    return product_out(row)


@router.delete("/products/{product_id}")
def delete_product(product_id: int, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)) -> dict:
    require_active(db, ws)
    row = _product(db, ws.id, product_id)
    active = db.scalar(select(Campaign.id).where(Campaign.product_id == row.id, Campaign.status == "active").limit(1))
    if active:
        raise AppError("有进行中的获客任务正在使用这个产品")
    row.archived = True
    db.commit()
    return {"ok": True}


@router.get("/campaigns")
def campaigns(ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    rows = db.scalars(select(Campaign).where(Campaign.workspace_id == ws.id).order_by(Campaign.id.desc())).all()
    return [campaign_out(db, row) for row in rows]


@router.post("/campaigns")
def create_campaign(body: CampaignIn, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)) -> dict:
    require_active(db, ws)
    product = _product(db, ws.id, body.product_id)
    if product.archived:
        raise AppError("产品已归档，不能创建任务")
    data = _campaign_data(db, ws.id, body)
    row = Campaign(workspace_id=ws.id, **data)
    db.add(row)
    db.commit()
    return campaign_out(db, row)


@router.post("/campaigns/suggest-keywords")
def campaign_keywords(
    product_id: int,
    platform: str | None = None,
    ws: Workspace = Depends(current_workspace),
    db: Session = Depends(get_db),
) -> dict:
    require_active(db, ws)
    product = _product(db, ws.id, product_id)
    check_ai_quota(db, ws.id, consts.AI_UNITS_KEYWORDS)
    try:
        words, usage = suggest_keywords(llm_config(db), product_brief(product), platform)
    except Exception as exc:
        raise AppError(str(exc), code=getattr(exc, "code", "ai_error")) from exc
    add_usage(db, ws.id, "ai_units", consts.AI_UNITS_KEYWORDS)
    add_usage(db, ws.id, "ai_tokens_in", usage.tokens_in)
    add_usage(db, ws.id, "ai_tokens_out", usage.tokens_out)
    db.commit()
    return {"keywords": words}


@router.get("/campaigns/{campaign_id}")
def campaign_detail(campaign_id: int, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)) -> dict:
    return campaign_out(db, _campaign(db, ws.id, campaign_id))


@router.put("/campaigns/{campaign_id}")
def update_campaign(campaign_id: int, body: CampaignIn, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)) -> dict:
    require_active(db, ws)
    row = _campaign(db, ws.id, campaign_id)
    data = _campaign_data(db, ws.id, body)
    for key, value in data.items():
        setattr(row, key, value)
    db.commit()
    return campaign_out(db, row)


@router.delete("/campaigns/{campaign_id}")
def delete_campaign(campaign_id: int, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)) -> dict:
    require_active(db, ws)
    row = _campaign(db, ws.id, campaign_id)
    row.status = "archived"
    db.commit()
    return {"ok": True}


@router.post("/campaigns/{campaign_id}/start")
def start_campaign(campaign_id: int, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)) -> dict:
    require_active(db, ws)
    row = _campaign(db, ws.id, campaign_id)
    if not row.keywords or not row.account_ids:
        raise AppError("请先填写关键词并选择账号")
    row.status = "active"
    row.next_scan_at = utcnow()
    db.commit()
    return campaign_out(db, row)


@router.post("/campaigns/{campaign_id}/pause")
def pause_campaign(campaign_id: int, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)) -> dict:
    require_active(db, ws)
    row = _campaign(db, ws.id, campaign_id)
    row.status = "paused"
    db.commit()
    return campaign_out(db, row)


@router.post("/campaigns/{campaign_id}/scan")
def scan_campaign(campaign_id: int, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)) -> dict:
    require_active(db, ws)
    row = _campaign(db, ws.id, campaign_id)
    now = utcnow()
    if row.last_scan_at and row.last_scan_at > now - timedelta(minutes=10):
        raise AppError("刚刚已经扫描过，请稍后再试")
    row.next_scan_at = now
    db.commit()
    return campaign_out(db, row)


@router.get("/leads")
def leads(
    campaign_id: int | None = None,
    platform: str | None = None,
    status: str | None = None,
    nurture_state: str | None = None,
    province: str = "",
    min_score: int | None = None,
    time_range: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    sort: str = "score",
    q: str = "",
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=100),
    ws: Workspace = Depends(current_workspace),
    db: Session = Depends(get_db),
) -> dict:
    stmt = select(Lead).where(Lead.workspace_id == ws.id)
    if nurture_state == "waiting":
        # 等养号来接的：已经是潜在客户，但还没安排
        stmt = stmt.where(Lead.nurture_state.is_(None), Lead.status.in_(consts.LEAD_PROSPECT_STATES))
    elif nurture_state:
        stmt = stmt.where(Lead.nurture_state.in_([item for item in nurture_state.split(",") if item]))
    if campaign_id:
        stmt = stmt.where(Lead.campaign_id == campaign_id)
    if platform:
        stmt = stmt.where(Lead.platform == platform)
    if min_score is not None:
        stmt = stmt.where(Lead.score.is_not(None), Lead.score >= min_score)
    start_at, end_at = resolve_time_window(time_range, date_from, date_to)
    lead_time = func.coalesce(Lead.content_at, Lead.created_at)
    if start_at is not None:
        stmt = stmt.where(lead_time >= start_at)
    if end_at is not None:
        stmt = stmt.where(lead_time < end_at)
    name = province.strip()
    if name:
        needles = location_needles(name)
        if not needles:
            stmt = stmt.where(false())
        else:
            stmt = stmt.where(or_(*(Lead.ip_location.contains(item) for item in needles)))
    if status:
        stmt = stmt.where(Lead.status.in_([item for item in status.split(",") if item]))
    if q:
        stmt = stmt.where(or_(Lead.nickname.ilike(f"%{q}%"), Lead.content.ilike(f"%{q}%")))
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    order = (lead_time.desc(), Lead.id.desc()) if sort == "time" else (Lead.score.desc().nullslast(), Lead.id.desc())
    rows = db.scalars(stmt.order_by(*order).offset((page - 1) * size).limit(size)).all()
    return {"total": total, "items": [lead_out(db, row) for row in rows]}


@router.get("/leads/pipeline")
def leads_pipeline(ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)) -> dict:
    """闭环的几个数（契约第 30.2 节）：读到多少人、筛出多少潜在客户、养号各做到哪一步。"""
    return nurture.pipeline(db, ws.id)


@router.post("/leads/{lead_id}/nurture")
def renurture_lead(lead_id: int, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)) -> dict:
    """没做成的养号互动重新安排一次：放回待安排，下一轮换个养号再来。"""
    require_active(db, ws)
    lead = _lead(db, ws.id, lead_id)
    if lead.nurture_state not in (None, consts.NURTURE_SKIPPED):
        raise AppError("这位潜在客户的互动已经在做或做完了", code="nurture_busy")
    if lead.status not in consts.LEAD_PROSPECT_STATES:
        raise AppError("只有潜在客户才会安排养号互动", code="not_prospect")
    nurture.release(lead)
    db.commit()
    return lead_out(db, lead)


@router.get("/leads/{lead_id}")
def lead_detail(lead_id: int, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)) -> dict:
    return lead_out(db, _lead(db, ws.id, lead_id), detail=True)


@router.post("/leads/{lead_id}/draft")
def draft_lead(lead_id: int, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)) -> dict:
    require_active(db, ws)
    lead = _lead(db, ws.id, lead_id)
    account = _draft_account(db, lead)
    current = db.scalar(
        select(OutreachAction).where(
            OutreachAction.lead_id == lead.id,
            OutreachAction.kind == consts.ACTION_KIND_REPLY,
            OutreachAction.state == consts.ACTION_DRAFT,
        ).order_by(OutreachAction.id.desc()).limit(1)
    )
    action = create_draft_action(db, lead, account, consts.ACTION_KIND_REPLY, auto=False, replace=current)
    db.commit()
    return action_out(db, action)


@router.post("/leads/batch")
def batch_leads(body: BatchIn, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)) -> dict:
    require_active(db, ws)
    ok = 0
    failed = []
    for lead_id in body.ids:
        try:
            lead = _lead(db, ws.id, lead_id)
            if body.op == "ignore":
                lead.status = consts.LEAD_IGNORED
            elif body.op == "restore":
                lead.status = consts.LEAD_QUALIFIED
            elif body.op == "blacklist":
                db.add(BlacklistEntry(workspace_id=ws.id, platform=lead.platform, platform_uid=lead.platform_uid))
                lead.status = consts.LEAD_IGNORED
            elif body.op in ("won", "lost"):
                lead.status = consts.LEAD_WON if body.op == "won" else consts.LEAD_LOST
            else:
                raise AppError("不支持的操作")
            ok += 1
        except Exception as exc:
            failed.append({"id": lead_id, "message": str(exc)})
    db.commit()
    return {"ok": ok, "failed": failed}


@router.get("/actions")
def actions(
    state: str | None = None,
    page: int = 1,
    size: int = 20,
    ws: Workspace = Depends(current_workspace),
    db: Session = Depends(get_db),
) -> dict:
    stmt = select(OutreachAction).where(OutreachAction.workspace_id == ws.id)
    if state:
        stmt = stmt.where(OutreachAction.state.in_([item for item in state.split(",") if item]))
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.scalars(stmt.order_by(OutreachAction.id.desc()).offset((page - 1) * size).limit(min(size, 100))).all()
    return {"total": total, "items": [action_out(db, row) for row in rows]}


@router.put("/actions/{action_id}")
def update_action(action_id: int, body: ActionTextIn, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)) -> dict:
    require_active(db, ws)
    action = _action(db, ws.id, action_id)
    if action.state not in (consts.ACTION_DRAFT, consts.ACTION_APPROVED):
        raise AppError("当前状态不能修改文案")
    if body.text is None and body.image_ids is None:
        raise AppError("请至少改文案或附图", code="empty_update")
    text = action.text if body.text is None else body.text.strip()
    if body.image_ids is None:
        image_ids = list(action.image_ids or ())
    else:
        image_ids = resolve_image_ids(db, ws.id, action.kind, body.image_ids)
    if not text and not image_ids:
        raise AppError("文案和附图不能都为空", code="empty_action")
    if len(text) > 500:
        raise AppError("文案最多 500 字", code="text_too_long", fields={"text": "最多 500 字"})
    action.text = text
    action.image_ids = image_ids
    action.check_result = (
        validate_text(text, platform=action.platform, kind=action.kind, own_links=reply_own_links(db, action)) if text else {"ok": True, "hits": []}
    )
    action.edited = True
    # 原来是已通过、新文案有禁止词：退回待确认（契约第 12.9 节）
    if action.state == consts.ACTION_APPROVED and not action.check_result.get("ok", True):
        action.state = consts.ACTION_DRAFT
        action.approved_at = None
        if action.lead_id:
            lead = db.get(Lead, action.lead_id)
            if lead:
                lead.status = consts.LEAD_DRAFTED
    db.commit()
    return action_out(db, action)


@router.post("/actions/{action_id}/regenerate")
def regenerate_action(action_id: int, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)) -> dict:
    require_active(db, ws)
    action = _action(db, ws.id, action_id)
    if action.state == consts.ACTION_DRAFT and not action.lead_id and action.target:
        regenerate_browse_comment(db, action)
        db.commit()
        return action_out(db, action)
    if action.state != consts.ACTION_DRAFT or not action.lead_id:
        raise AppError("当前状态不能重新生成")
    lead = _lead(db, ws.id, action.lead_id)
    create_draft_action(db, lead, db.get(PlatformAccount, action.account_id), action.kind, replace=action)
    db.commit()
    return action_out(db, action)


@router.post("/actions/batch")
def batch_actions(body: BatchIn, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)) -> dict:
    require_active(db, ws)
    ok = 0
    failed = []
    for action_id in body.ids:
        try:
            action = _action(db, ws.id, action_id)
            if body.op == "approve":
                hits = (action.check_result or {}).get("hits") or []
                if any(hit.get("level") == "block" for hit in hits):
                    raise AppError("文案含有禁止内容，请修改后再通过")
                if any(hit.get("level") == "warn" for hit in hits) and not body.force:
                    raise AppError("文案有风险提示，确认后再通过")
                action.state = consts.ACTION_APPROVED
                action.approved_at = utcnow()
                if action.lead_id:
                    db.get(Lead, action.lead_id).status = consts.LEAD_QUEUED
            elif body.op in ("reject", "cancel"):
                action.state = consts.ACTION_REJECTED if body.op == "reject" else consts.ACTION_CANCELLED
                if action.lead_id:
                    db.get(Lead, action.lead_id).status = consts.LEAD_QUALIFIED
                if action.target:
                    sync_action_activity(db, action, None)
                    nurture.after_comment(db, action)
            elif body.op == "retry":
                # 没发出去的再发一次（契约第 33 节）：只对确实没发出去、而且再发有意义的开放；结果不确定的不在这里
                if action.state != consts.ACTION_FAILED:
                    raise AppError("只有没发出去的才能再发一次")
                if action.error_code in NO_RESEND_ERRORS:
                    raise AppError("这条再发也发不出去：对方的内容没了、不让回，或者平台拒绝了这段话")
                hits = (action.check_result or {}).get("hits") or []
                if any(hit.get("level") == "block" for hit in hits):
                    raise AppError("文案含有禁止内容，请修改后再通过")
                action.state = consts.ACTION_APPROVED
                action.approved_at = utcnow()
                action.job_id = None
                action.queued_at = None
                action.error_code = None
                action.error = None
                if action.lead_id:
                    db.get(Lead, action.lead_id).status = consts.LEAD_QUEUED
            else:
                raise AppError("不支持的操作")
            ok += 1
        except Exception as exc:
            failed.append({"id": action_id, "message": str(exc)})
    db.commit()
    return {"ok": ok, "failed": failed}


@router.post("/actions/{action_id}/resolve")
def resolve_action(action_id: int, body: ResolveIn, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)) -> dict:
    require_active(db, ws)
    action = _action(db, ws.id, action_id)
    if action.state != consts.ACTION_UNCERTAIN or body.result not in (consts.ACTION_SENT, consts.ACTION_FAILED):
        raise AppError("只能核对结果不确定的发送记录")
    action.state = body.result
    db.commit()
    return action_out(db, action)


@router.get("/blacklist")
def blacklist(ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    rows = db.scalars(select(BlacklistEntry).where(BlacklistEntry.workspace_id == ws.id).order_by(BlacklistEntry.id.desc())).all()
    return [row.__dict__ | {"created_at": iso(row.created_at)} for row in rows]


@router.post("/blacklist")
def add_blacklist(body: BlacklistIn, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)) -> dict:
    require_active(db, ws)
    row = BlacklistEntry(workspace_id=ws.id, **body.model_dump())
    db.add(row)
    db.commit()
    return {"id": row.id}


@router.delete("/blacklist/{entry_id}")
def delete_blacklist(entry_id: int, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)) -> dict:
    require_active(db, ws)
    row = db.get(BlacklistEntry, entry_id)
    if not row or row.workspace_id != ws.id:
        raise NotFound("黑名单不存在")
    db.delete(row)
    db.commit()
    return {"ok": True}


def _product(db: Session, workspace_id: int, product_id: int) -> Product:
    row = db.get(Product, product_id)
    if not row or row.workspace_id != workspace_id:
        raise NotFound("产品不存在")
    return row


def _campaign(db: Session, workspace_id: int, campaign_id: int) -> Campaign:
    row = db.get(Campaign, campaign_id)
    if not row or row.workspace_id != workspace_id:
        raise NotFound("获客任务不存在")
    return row


def _lead(db: Session, workspace_id: int, lead_id: int) -> Lead:
    row = db.get(Lead, lead_id)
    if not row or row.workspace_id != workspace_id:
        raise NotFound("线索不存在")
    return row


def _action(db: Session, workspace_id: int, action_id: int) -> OutreachAction:
    row = db.get(OutreachAction, action_id)
    if not row or row.workspace_id != workspace_id:
        raise NotFound("发送记录不存在")
    return row


def _campaign_data(db: Session, workspace_id: int, body: CampaignIn) -> dict[str, Any]:
    keywords = []
    for item in body.keywords:
        text = item.strip()
        if text and text not in keywords:
            if len(text) > 30 or len(keywords) >= 20:
                raise AppError("关键词最多 20 个，每个最多 30 字")
            keywords.append(text)
    for account_id in body.account_ids:
        account = db.get(PlatformAccount, account_id)
        if not account or account.workspace_id != workspace_id or account.platform not in body.platforms:
            raise AppError("请选择属于本工作区且平台匹配的账号")
    return body.model_dump() | {"keywords": keywords}


def _draft_account(db: Session, lead: Lead) -> PlatformAccount:
    account = db.get(PlatformAccount, lead.found_by_account_id) if lead.found_by_account_id else None
    if account and account.state == consts.ACCOUNT_ACTIVE:
        return account
    campaign = db.get(Campaign, lead.campaign_id)
    for account_id in campaign.account_ids or []:
        row = db.get(PlatformAccount, account_id)
        if row and row.platform == lead.platform and row.state == consts.ACCOUNT_ACTIVE:
            return row
    raise AppError("没有可用账号生成草稿")


def _usage(db: Session, workspace_id: int, period: str, metric: str) -> int:
    return db.scalar(
        select(UsageCounter.value).where(
            UsageCounter.workspace_id == workspace_id,
            UsageCounter.account_id == 0,
            UsageCounter.period == period,
            UsageCounter.metric == metric,
        )
    ) or 0


def _account_state_count(db: Session, workspace_id: int, state: str) -> int:
    return db.scalar(
        select(func.count()).select_from(PlatformAccount).where(
            PlatformAccount.workspace_id == workspace_id,
            PlatformAccount.state == state,
        )
    ) or 0


def _runner_counts(db: Session, workspace_id: int) -> dict[str, int]:
    """没被移除的执行端有几个、其中几个在线（心跳在 90 秒内）。"""
    rows = db.scalars(select(Runner).where(Runner.workspace_id == workspace_id, Runner.revoked_at.is_(None))).all()
    return {"total": len(rows), "online": sum(1 for row in rows if is_runner_online(row))}


def _cn_day_offset(offset: int) -> str:
    return (utcnow() + timedelta(hours=8) - timedelta(days=offset)).strftime("%Y-%m-%d")
