"""起草与文本检查（契约第 8 节、第 9 节 `mk_draft`、第 12.8 节、第 12.9 节）。

调度任务 `mk_draft` 和商家端接口（`POST /leads/{id}/draft`、`POST /actions/{id}/regenerate`、
`PUT /actions/{id}`、线索批量操作的 `draft`）共用这里的函数，不各写一套。

函数签名由总控定，实现归「调度」任务；签名需要调整时在交付说明里提出。
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..ai import AiError, ProductBrief, check_text, draft_message, own_links_in, risk_words_for
from ..core import site
from ..core.db import utcnow
from ..core.errors import AppError
from . import aiquota, consts
from . import blacklist
from .limits import dispatch_capacity
from .models import Campaign, Item, Lead, OutreachAction, PlatformAccount, Product
from .phase2_service import default_reply_images, engager_instruction


def check_action_text(db: Session, *, workspace_id: int, product_id: int | None, platform: str, kind: str, text: str) -> dict[str, Any]:
    """检查一段要发出去的文本，返回 `{"ok": bool, "hits": [{"word", "kind", "level"}]}`（存进 `check_result`）。

    词表 = 站点设置 `risk_words`（经 `api.ai.risk_words_for` 按平台和种类取）加上产品的禁用词。
    """
    product = db.get(Product, product_id) if product_id else None
    banned_words = product.banned_words if product and product.banned_words else []
    risk = risk_words_for(site.get(db, "risk_words"), platform, kind)
    # 获客回复结尾接的引导话是商家自己写的，里面的网址不拦，记一条提醒（契约第 12.7 节）
    own = own_links_in(product.cta or "") if product and kind == consts.ACTION_KIND_REPLY else ()
    result = check_text(text, platform=platform, kind=kind, banned_words=banned_words, risk=risk, own_links=own)
    return {"ok": result.ok, "hits": [hit.__dict__ for hit in result.hits]}


def choose_account(db: Session, lead: Lead, *, now: datetime | None = None) -> PlatformAccount | None:
    """给一条线索挑用来触达的账号；没有可用的返回 None。

    优先发现这条线索的账号；它不可用（不是 `active`、已移除、已不在任务的账号列表里、因降档超出执行位）时，
    用任务里同平台、`active`、今日余量最多的账号。
    """
    now = now or utcnow()
    campaign = db.get(Campaign, lead.campaign_id)
    if campaign is None:
        return None
    allowed_ids = set(campaign.account_ids or [])
    preferred = db.get(PlatformAccount, lead.found_by_account_id) if lead.found_by_account_id else None
    if _account_usable(db, preferred, lead, allowed_ids, now):
        return preferred
    candidates = []
    for account_id in campaign.account_ids or []:
        account = db.get(PlatformAccount, account_id)
        if _account_usable(db, account, lead, allowed_ids, now):
            candidates.append(account)
    if not candidates:
        return None
    candidates.sort(key=lambda item: dispatch_capacity(db, item, consts.ACTION_KIND_REPLY, now), reverse=True)
    return candidates[0]


def draft_for_lead(
    db: Session,
    lead: Lead,
    *,
    kind: str | None = None,
    account: PlatformAccount | None = None,
    auto: bool = False,
    now: datetime | None = None,
    workflow_instruction: str = "",
) -> OutreachAction:
    """给线索生成草稿，返回动作。先看额度、再调模型、成功后才记用量（`aiquota` 的三步）。

    - `kind` 不给时按线索来源定：`source=comment` → `reply`，`source=post` → `comment`。
    - `account` 不给时用 `choose_account`。
    - 这条线索已有 `draft` 状态的同种类动作：在原动作上换文本并重新检查（重新生成），不新建。
    - `auto=True` 且文本检查通过：动作直接 `approved`、线索 `queued`；否则动作 `draft`、线索 `drafted`。
    - 起草时把这个账号最近发过的 10 条文本作为 `avoid_texts`。

    不能起草时抛 `AppError`，`code` 取：
    `ai_quota_exceeded`（额度不够）、`ai_unavailable` / `ai_bad_output`（模型问题，线索状态不变）、
    `no_account`（没有可用账号）、`duplicate_target`（这个人已经有占着名额的动作；同时把线索记 `duplicate`）、
    `already_in_progress`（这条线索已有 `approved` 及之后状态的动作）、`blacklisted`（目标在黑名单里；线索记 `ignored`）。
    """
    now = now or utcnow()
    kind = kind or (consts.ACTION_KIND_REPLY if lead.source == "comment" else consts.ACTION_KIND_COMMENT)
    if blacklist.matches(db, lead.workspace_id, lead.platform, platform_uid=lead.platform_uid, nickname=lead.nickname, content=lead.content):
        lead.status = consts.LEAD_IGNORED
        raise AppError("目标已在黑名单中", code="blacklisted")
    existing = _existing_action(db, lead, kind)
    if existing and existing.state in consts.ACTION_ONCE_STATES and existing.state != consts.ACTION_DRAFT:
        raise AppError("这条线索已有进行中的触达动作", code="already_in_progress")
    if _target_in_progress(db, lead, kind, existing):
        lead.status = consts.LEAD_DUPLICATE
        raise AppError("这个人已经有触达动作", code="duplicate_target")
    account = account or choose_account(db, lead, now=now)
    if account is None:
        raise AppError("没有可用账号", code="no_account")
    product = db.get(Product, lead.product_id)
    item = db.get(Item, lead.item_id) if lead.item_id else None
    aiquota.ensure(db, lead.workspace_id, consts.AI_UNITS_DRAFT, now)
    try:
        draft = draft_message(
            aiquota.llm_config(db),
            _brief(product),
            platform=lead.platform,
            kind=kind,
            comment_text=lead.content,
            nickname=lead.nickname or "",
            item_title=item.title if item else "",
            source=lead.source,
            avoid_texts=_recent_texts(db, account.id),
            risk=risk_words_for(site.get(db, "risk_words"), lead.platform, kind),
            workflow_instruction=workflow_instruction or engager_instruction(db, lead.workspace_id),
            append_cta=kind == consts.ACTION_KIND_REPLY,
        )
    except AiError as exc:
        raise AppError(str(exc), code=getattr(exc, "code", "ai_error")) from exc
    aiquota.charge(db, lead.workspace_id, consts.AI_UNITS_DRAFT, draft.usage, now)
    check = check_action_text(
        db,
        workspace_id=lead.workspace_id,
        product_id=lead.product_id,
        platform=lead.platform,
        kind=kind,
        text=draft.text,
    )
    state = consts.ACTION_APPROVED if auto and check["ok"] else consts.ACTION_DRAFT
    action = existing if existing and existing.state == consts.ACTION_DRAFT else None
    if action is None:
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
        )
        db.add(action)
    action.account_id = account.id
    action.text = draft.text
    action.state = state
    action.check_result = check
    action.ai = {"model": draft.model, "units": consts.AI_UNITS_DRAFT}
    action.image_ids = list(action.image_ids or ()) or default_reply_images(db, lead.campaign_id, kind)
    action.approved_at = now if state == consts.ACTION_APPROVED else None
    lead.status = consts.LEAD_QUEUED if state == consts.ACTION_APPROVED else consts.LEAD_DRAFTED
    db.flush()
    return action


def _account_usable(db: Session, account: PlatformAccount | None, lead: Lead, allowed_ids: set[int], now: datetime) -> bool:
    if account is None or account.id not in allowed_ids:
        return False
    if account.platform != lead.platform or account.state != consts.ACCOUNT_ACTIVE:
        return False
    return dispatch_capacity(db, account, consts.ACTION_KIND_REPLY, now) > 0


def _existing_action(db: Session, lead: Lead, kind: str) -> OutreachAction | None:
    return db.scalar(
        select(OutreachAction).where(
            OutreachAction.lead_id == lead.id,
            OutreachAction.kind == kind,
            OutreachAction.origin == consts.ORIGIN_OUTREACH,
        ).order_by(OutreachAction.id.desc()).limit(1)
    )


def _target_in_progress(db: Session, lead: Lead, kind: str, existing: OutreachAction | None) -> bool:
    row = db.scalar(
        select(OutreachAction).where(
            OutreachAction.workspace_id == lead.workspace_id,
            OutreachAction.platform == lead.platform,
            OutreachAction.target_uid == lead.platform_uid,
            OutreachAction.kind == kind,
            OutreachAction.state.in_(consts.ACTION_ONCE_STATES),
        ).order_by(OutreachAction.id.desc()).limit(1)
    )
    return bool(row and (existing is None or row.id != existing.id))


def _recent_texts(db: Session, account_id: int) -> list[str]:
    rows = db.scalars(
        select(OutreachAction.text).where(
            OutreachAction.account_id == account_id,
            OutreachAction.state == consts.ACTION_SENT,
        ).order_by(OutreachAction.sent_at.desc()).limit(10)
    ).all()
    return [text for text in rows if text]


def _brief(product: Product | None) -> ProductBrief:
    if product is None:
        return ProductBrief(name="")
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
