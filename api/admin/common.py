"""管理后台通用接口。

本模块承接用户、订单、支付、卡密、代理、设置和报表等与营销域无关的接口。
"""
from __future__ import annotations

import csv
import io
import json
import re
from datetime import datetime, timedelta
from typing import Any, Literal

from fastapi import APIRouter, Body, Depends, Query, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from .. import notify
from ..agent import service as agent_service
from ..billing import cardkey
from ..billing import service as billing
from ..billing.router import order_out
from ..core import site
from ..core.crypto import hash_password
from ..core.db import get_db, utcnow
from ..core.errors import AppError, Conflict, Forbidden, NotFound
from ..core.security import audit, client_ip, require_admin, require_staff
from ..core.util import CN_TZ, iso, yuan
from ..models import (
    AgentRate,
    CardKey,
    Commission,
    Merchant,
    Order,
    PayNotify,
    Plan,
    RechargePackage,
    Refund,
    User,
    UserSession,
    WalletLedger,
    Withdrawal,
    Workspace,
)
from ..payments import service as pay
from ..payments.base import OrderInfo, PaymentError
from ..payments.registry import CHANNEL_NAMES, channel_classes
from ..workspaces.router import workspace_out

router = APIRouter(prefix="/api/v1/admin", tags=["admin"])


def _page(db: Session, stmt, page: int, size: int):
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.scalars(stmt.offset((page - 1) * size).limit(size)).all()
    return total, rows


def _user_row(db: Session, user: User) -> dict:
    workspace = db.scalar(select(Workspace).where(Workspace.owner_id == user.id))
    out = {
        "id": user.id,
        "phone": user.phone,
        "username": user.username,
        "nickname": user.nickname,
        "role": user.role,
        "status": user.status,
        "balance_cents": user.balance_cents,
        "commission_cents": user.commission_cents,
        "agent_level": user.agent_level,
        "agent_rate_bp": user.agent_rate_bp,
        "effective_rate_bp": agent_service.rate_of(db, user),
        "parent_id": user.parent_id,
        "invite_code": user.invite_code,
        "created_at": iso(user.created_at),
        "last_login_at": iso(user.last_login_at),
        "last_login_ip": user.last_login_ip,
    }
    if workspace:
        ws = workspace_out(db, workspace)
        sub = ws["subscription"]
        out.update(
            workspace_name=workspace.name,
            plan_name=sub["plan_name"] if sub else None,
            expire_at=sub["expire_at"] if sub else None,
        )
    else:
        out.update(workspace_name=None, plan_name=None, expire_at=None)
    return out


@router.get("/users/{uid}")
def user_detail(uid: int, staff: User = Depends(require_staff), db: Session = Depends(get_db)):
    user = db.get(User, uid)
    if not user:
        raise NotFound("用户不存在")
    workspace = db.scalar(select(Workspace).where(Workspace.owner_id == uid))
    orders = db.scalars(select(Order).where(Order.user_id == uid).order_by(Order.id.desc()).limit(20)).all()
    ledger = db.scalars(
        select(WalletLedger).where(WalletLedger.user_id == uid).order_by(WalletLedger.id.desc()).limit(20)
    ).all()
    sessions = db.scalars(
        select(UserSession).where(
            UserSession.user_id == uid,
            UserSession.revoked_at.is_(None),
            UserSession.expires_at > utcnow(),
        )
    ).all()
    return {
        "user": _user_row(db, user),
        "parent": _user_row(db, db.get(User, user.parent_id)) if user.parent_id else None,
        "downlines": db.scalar(select(func.count()).select_from(User).where(User.parent_id == uid)) or 0,
        "workspace": workspace_out(db, workspace) if workspace else None,
        "orders": [order_out(db, order) for order in orders],
        "ledger": [
            {
                "delta_cents": row.delta_cents,
                "balance_after": row.balance_after,
                "kind": row.kind,
                "remark": row.remark,
                "created_at": iso(row.created_at),
            }
            for row in ledger
        ],
        "sessions": [
            {
                "id": row.id,
                "device": row.device_name,
                "platform": row.platform,
                "ip": row.ip,
                "last_seen_at": iso(row.last_seen_at),
            }
            for row in sessions
        ],
    }


class UserPatch(BaseModel):
    status: Literal[1, 2] | None = None
    role: Literal["user", "support", "admin"] | None = None
    nickname: str | None = Field(default=None, max_length=60)
    agent_level: int | None = Field(default=None, ge=0, le=9)
    agent_rate_bp: int | None = Field(default=None, ge=-1, le=9000)
    parent_id: int | None = None


@router.patch("/users/{uid}")
def patch_user(
    uid: int,
    body: UserPatch,
    request: Request,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    user = db.get(User, uid)
    if not user:
        raise NotFound("用户不存在")
    changes = body.model_dump(exclude_unset=True)
    if changes.get("role") and user.id == admin.id and changes["role"] != "admin":
        raise AppError("不能取消自己的管理员身份")
    if "parent_id" in changes:
        parent = db.get(User, changes["parent_id"]) if changes["parent_id"] else None
        if changes["parent_id"] and not parent:
            raise NotFound("上级用户不存在")
        while parent:
            if parent.id == user.id:
                raise AppError("不能形成循环邀请关系")
            parent = db.get(User, parent.parent_id) if parent.parent_id else None
        user.parent_id = changes["parent_id"]
    if "agent_level" in changes:
        if changes["agent_level"] > int(site.get(db, "agent")["max_levels"]):
            raise AppError("代理层级超出站点设置")
        user.agent_level = changes["agent_level"]
    if "agent_rate_bp" in changes:
        rate = changes["agent_rate_bp"]
        if rate is None or rate < 0:
            user.agent_rate_bp = None
        else:
            agent_service.check_rate(db, user, rate)
            user.agent_rate_bp = rate
    for key in ("status", "role", "nickname"):
        if key in changes and changes[key] is not None:
            setattr(user, key, changes[key])
    if changes.get("status") == 2:
        for session in db.scalars(
            select(UserSession).where(UserSession.user_id == uid, UserSession.revoked_at.is_(None))
        ):
            session.revoked_at = utcnow()
            session.revoke_reason = "banned"
    audit(db, admin.id, "user.update", f"user:{uid}", changes, client_ip(request))
    db.commit()
    return _user_row(db, user)


class AdjustIn(BaseModel):
    delta_cents: int
    remark: str = Field(min_length=2, max_length=200)
    request_id: str = Field(min_length=8, max_length=40)


@router.post("/users/{uid}/balance")
def adjust_balance(
    uid: int,
    body: AdjustIn,
    request: Request,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    if body.delta_cents == 0:
        raise AppError("金额不能为 0")
    row = billing.wallet_change(
        db,
        uid,
        body.delta_cents,
        "admin",
        idem_key=f"admin:{body.request_id}",
        ref=f"admin:{admin.id}",
        remark=body.remark,
    )
    if row is None:
        raise Conflict("这次操作已经提交过了")
    audit(db, admin.id, "user.balance", f"user:{uid}", {"delta": body.delta_cents}, client_ip(request))
    notify.send(db, uid, "billing", "余额变动", body.remark, "/wallet")
    db.commit()
    return {"balance_cents": db.get(User, uid).balance_cents}


class PasswordIn(BaseModel):
    password: str = Field(min_length=8, max_length=64)


@router.post("/users/{uid}/password")
def reset_password(
    uid: int,
    body: PasswordIn,
    request: Request,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    user = db.get(User, uid)
    if not user:
        raise NotFound("用户不存在")
    user.password_hash = hash_password(body.password)
    for session in db.scalars(
        select(UserSession).where(UserSession.user_id == uid, UserSession.revoked_at.is_(None))
    ):
        session.revoked_at = utcnow()
        session.revoke_reason = "password_reset"
    audit(db, admin.id, "user.reset_password", f"user:{uid}", None, client_ip(request))
    db.commit()
    return {"ok": True}


def _order(db: Session, order_no: str) -> Order:
    order = db.scalar(select(Order).where(Order.order_no == order_no))
    if not order:
        raise NotFound("订单不存在")
    return order


@router.get("/orders")
def orders(
    q: str = "",
    status: int | None = None,
    channel: str | None = None,
    kind: str | None = None,
    claimed: bool | None = None,
    mismatch: bool | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=100),
    staff: User = Depends(require_staff),
    db: Session = Depends(get_db),
):
    stmt = select(Order)
    if q:
        stmt = stmt.where(
            or_(Order.order_no == q, Order.transfer_code == q, Order.channel_trade_no == q)
        )
    if status is not None:
        stmt = stmt.where(Order.status == status)
    if channel:
        stmt = stmt.where(Order.pay_channel == channel)
    if kind:
        stmt = stmt.where(Order.kind == kind)
    if claimed:
        stmt = stmt.where(Order.claimed_paid_at.is_not(None), Order.status == billing.PENDING)
    if mismatch:
        stmt = stmt.where(Order.amount_mismatch.is_(True))
    if date_from:
        stmt = stmt.where(Order.created_at >= datetime.fromisoformat(date_from) - timedelta(hours=8))
    if date_to:
        stmt = stmt.where(
            Order.created_at < datetime.fromisoformat(date_to) + timedelta(days=1) - timedelta(hours=8)
        )
    total, rows = _page(db, stmt.order_by(Order.id.desc()), page, size)
    items = []
    for order in rows:
        item = order_out(db, order)
        user = db.get(User, order.user_id)
        item.update(
            user_id=order.user_id,
            user_phone=user.phone if user else None,
            merchant_id=order.merchant_id,
            transfer_code=order.transfer_code,
            claimed_paid_at=iso(order.claimed_paid_at),
            amount_mismatch=order.amount_mismatch,
            channel_trade_no=order.channel_trade_no,
        )
        items.append(item)
    return {"total": total, "items": items}


@router.get("/orders/{order_no}")
def order_detail(order_no: str, staff: User = Depends(require_staff), db: Session = Depends(get_db)):
    order = _order(db, order_no)
    out = order_out(db, order, True)
    merchant = db.get(Merchant, order.merchant_id) if order.merchant_id else None
    out.update(
        user=_user_row(db, db.get(User, order.user_id)),
        merchant=(
            {"id": merchant.id, "name": merchant.name, "channel": merchant.channel}
            if merchant
            else None
        ),
        channel_trade_no=order.channel_trade_no,
        transfer_code=order.transfer_code,
        amount_mismatch=order.amount_mismatch,
        remark=order.remark,
        client_ip=order.client_ip,
        scene=order.scene,
        suggested_refund_cents=pay.prorated_refund(db, order) if order.status in (1, 4) else 0,
        refundable_cents=pay.refundable_cents(order),
        refunds=[
            {
                "refund_no": row.refund_no,
                "amount_cents": row.amount_cents,
                "status": row.status,
                "reason": row.reason,
                "to_balance": row.to_balance,
                "error": row.error,
                "created_at": iso(row.created_at),
            }
            for row in db.scalars(select(Refund).where(Refund.order_id == order.id))
        ],
        notifies=[
            {
                "id": row.id,
                "verified": row.verified,
                "handled": row.handled,
                "error": row.error,
                "received_at": iso(row.received_at),
            }
            for row in db.scalars(
                select(PayNotify).where(PayNotify.order_no == order.order_no).order_by(PayNotify.id)
            )
        ],
        commissions=[
            {
                "agent_id": row.agent_id,
                "level": row.level,
                "rate_bp": row.rate_bp,
                "amount_cents": row.amount_cents,
                "status": row.status,
            }
            for row in db.scalars(select(Commission).where(Commission.order_id == order.id))
        ],
    )
    return out


@router.post("/orders/{order_no}/close")
def close_order(
    order_no: str,
    request: Request,
    staff: User = Depends(require_staff),
    db: Session = Depends(get_db),
):
    order = _order(db, order_no)
    pay.close_with_remote(db, order, f"admin:{staff.id}")
    audit(db, staff.id, "order.close", order_no, None, client_ip(request))
    db.commit()
    return order_out(db, order, True)


class ConfirmIn(BaseModel):
    amount_cents: int = Field(ge=1)
    remark: str = Field(default="", max_length=120)


@router.post("/orders/{order_no}/confirm-paid")
def confirm_paid(
    order_no: str,
    body: ConfirmIn,
    request: Request,
    staff: User = Depends(require_staff),
    db: Session = Depends(get_db),
):
    order = _order(db, order_no)
    if order.status not in (billing.PENDING, billing.CLOSED):
        raise Conflict("订单不是待支付状态")
    if order.pay_channel not in billing.MANUAL_CHANNELS and staff.role != "admin":
        raise Forbidden("非人工渠道只有管理员可以确认")
    if body.amount_cents != order.amount_cents:
        raise AppError(f"到账金额与订单金额 {yuan(order.amount_cents)} 元不一致")
    order.amount_mismatch = False
    channel = order.pay_channel if order.pay_channel in billing.MANUAL_CHANNELS else "admin"
    _, newly = billing.mark_paid(
        db,
        order.order_no,
        body.amount_cents,
        channel=channel,
        trade_no=order.channel_trade_no or f"MANUAL{order.id}",
        actor_id=staff.id,
    )
    audit(db, staff.id, "order.confirm_paid", order_no, body.model_dump(), client_ip(request))
    db.commit()
    if newly:
        billing.after_paid(order.id)
    return order_out(db, order, True)


@router.post("/orders/{order_no}/query")
def query_order(order_no: str, staff: User = Depends(require_staff), db: Session = Depends(get_db)):
    order = _order(db, order_no)
    pay.query_and_settle(db, order)
    db.refresh(order)
    return order_out(db, order, True)


class RefundIn(BaseModel):
    amount_cents: int = Field(ge=1)
    reason: str = Field(min_length=2, max_length=200)
    to_balance: bool = False


@router.post("/orders/{order_no}/refund")
def refund(
    order_no: str,
    body: RefundIn,
    request: Request,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    row = pay.refund(
        db,
        _order(db, order_no),
        body.amount_cents,
        body.reason,
        admin,
        to_balance=body.to_balance,
        ip=client_ip(request),
    )
    return {"refund_no": row.refund_no, "status": row.status, "to_balance": row.to_balance, "error": row.error}


@router.get("/pay-notifies")
def pay_notifies(
    order_no: str | None = None,
    failed: bool = False,
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=100),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    stmt = select(PayNotify)
    if order_no:
        stmt = stmt.where(PayNotify.order_no == order_no)
    if failed:
        stmt = stmt.where(PayNotify.error.is_not(None))
    total, rows = _page(db, stmt.order_by(PayNotify.id.desc()), page, size)
    return {
        "total": total,
        "items": [
            {
                "id": row.id,
                "channel": row.channel,
                "merchant_id": row.merchant_id,
                "order_no": row.order_no,
                "verified": row.verified,
                "handled": row.handled,
                "error": row.error,
                "received_at": iso(row.received_at),
            }
            for row in rows
        ],
    }


def merchant_out(merchant: Merchant) -> dict:
    cls = channel_classes().get(merchant.channel)
    config = pay.merchant_config(merchant) if merchant.config_enc else {}
    shown = {}
    for field in cls.CONFIG_FIELDS if cls else []:
        value = config.get(field["key"], "")
        shown[field["key"]] = "已设置" if field.get("secret") and value else value
    return {
        "id": merchant.id,
        "channel": merchant.channel,
        "channel_name": CHANNEL_NAMES.get(merchant.channel, merchant.channel),
        "name": merchant.name,
        "enabled": merchant.enabled,
        "sandbox": merchant.sandbox,
        "priority": merchant.priority,
        "time_start": merchant.time_start,
        "time_end": merchant.time_end,
        "min_cents": merchant.min_cents,
        "max_cents": merchant.max_cents,
        "methods": [item for item in (merchant.methods or "").split(",") if item],
        "remark": merchant.remark,
        "config": shown,
        "notify_url": pay.notify_url(merchant),
        "updated_at": iso(merchant.updated_at),
    }


class MerchantIn(BaseModel):
    channel: str | None = None
    name: str = Field(min_length=1, max_length=60)
    enabled: bool = False
    sandbox: bool = False
    priority: int = 0
    time_start: str | None = None
    time_end: str | None = None
    min_cents: int = Field(default=0, ge=0)
    max_cents: int = Field(default=0, ge=0)
    methods: list[str] = []
    remark: str | None = Field(default=None, max_length=200)
    config: dict[str, Any] = {}


def _apply_merchant(merchant: Merchant, body: MerchantIn) -> None:
    cls = channel_classes().get(merchant.channel)
    if not cls:
        raise AppError("不支持的渠道")
    old = pay.merchant_config(merchant) if merchant.config_enc else {}
    config = dict(old)
    for key, value in body.config.items():
        if value not in ("", "已设置"):
            config[key] = str(value).strip().replace("\\n", "\n")
    if body.enabled:
        try:
            cls.validate_config(config)
            cls(merchant.id or 0, config, sandbox=body.sandbox, notify_url="https://x")
        except Exception as exc:
            raise AppError(f"参数不完整或密钥格式不正确：{exc}") from exc
    pay.save_merchant_config(merchant, config)
    merchant.name = body.name
    merchant.enabled = body.enabled
    merchant.sandbox = body.sandbox
    merchant.priority = body.priority
    merchant.time_start = body.time_start
    merchant.time_end = body.time_end
    merchant.min_cents = body.min_cents
    merchant.max_cents = body.max_cents
    merchant.methods = ",".join(body.methods) or None
    merchant.remark = body.remark


@router.get("/merchants")
def merchants(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    channels = [
        {
            "code": code,
            "name": CHANNEL_NAMES.get(code, cls.name),
            "fields": cls.CONFIG_FIELDS,
            "methods": [{"code": key, "name": value} for key, value in cls.METHODS.items()],
        }
        for code, cls in channel_classes().items()
    ]
    rows = db.scalars(select(Merchant).order_by(Merchant.priority.desc(), Merchant.id)).all()
    return {"channels": channels, "items": [merchant_out(row) for row in rows]}


@router.post("/merchants")
def create_merchant(
    body: MerchantIn,
    request: Request,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    if not body.channel or body.channel not in channel_classes():
        raise AppError("请选择渠道")
    row = Merchant(channel=body.channel, name=body.name, config_enc="")
    db.add(row)
    db.flush()
    _apply_merchant(row, body)
    audit(db, admin.id, "merchant.create", f"merchant:{row.id}", None, client_ip(request))
    db.commit()
    return merchant_out(row)


@router.put("/merchants/{mid}")
def update_merchant(
    mid: int,
    body: MerchantIn,
    request: Request,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    row = db.get(Merchant, mid)
    if not row:
        raise NotFound("商户不存在")
    _apply_merchant(row, body)
    audit(db, admin.id, "merchant.update", f"merchant:{mid}", None, client_ip(request))
    db.commit()
    return merchant_out(row)


@router.delete("/merchants/{mid}")
def delete_merchant(
    mid: int,
    request: Request,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    row = db.get(Merchant, mid)
    if not row:
        raise NotFound("商户不存在")
    if db.scalar(select(func.count()).select_from(Order).where(Order.merchant_id == mid)):
        row.enabled = False
    else:
        db.delete(row)
    audit(db, admin.id, "merchant.delete", f"merchant:{mid}", None, client_ip(request))
    db.commit()
    return {"ok": True}


@router.post("/merchants/{mid}/test")
def test_merchant(mid: int, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    row = db.get(Merchant, mid)
    if not row:
        raise NotFound("商户不存在")
    try:
        channel = pay.channel_of(row)
        result = channel.query(
            OrderInfo(
                order_no="TEST" + utcnow().strftime("%Y%m%d%H%M%S"),
                amount_cents=1,
                subject="test",
            )
        )
        return {"ok": True, "message": f"连接正常（查单返回 {result.status}）"}
    except PaymentError as exc:
        return {"ok": False, "message": str(exc)}
    except Exception as exc:
        return {"ok": False, "message": f"{exc.__class__.__name__}: {exc}"[:200]}


class PackageIn(BaseModel):
    amount_cents: int = Field(ge=100)
    bonus_cents: int = Field(default=0, ge=0)
    enabled: bool = True
    sort_order: int = 0


@router.get("/recharge-packages")
def packages(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    rows = db.scalars(select(RechargePackage).order_by(RechargePackage.sort_order)).all()
    return {
        "items": [
            {
                "id": row.id,
                "amount_cents": row.amount_cents,
                "bonus_cents": row.bonus_cents,
                "enabled": row.enabled,
                "sort_order": row.sort_order,
            }
            for row in rows
        ]
    }


@router.post("/recharge-packages")
def create_package(body: PackageIn, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    row = RechargePackage(**body.model_dump())
    db.add(row)
    db.commit()
    return {"id": row.id}


@router.put("/recharge-packages/{pid}")
def update_package(
    pid: int,
    body: PackageIn,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    row = db.get(RechargePackage, pid)
    if not row:
        raise NotFound("充值档位不存在")
    for key, value in body.model_dump().items():
        setattr(row, key, value)
    db.commit()
    return {"id": row.id}


class CardGenIn(BaseModel):
    kind: Literal["plan", "balance"]
    count: int = Field(ge=1, le=1000)
    plan_id: int | None = None
    amount_cents: int = Field(default=0, ge=0)
    expire_days: int = Field(default=0, ge=0, le=3650)


@router.post("/cardkeys")
def generate_cards(
    body: CardGenIn,
    request: Request,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    batch, codes = cardkey.generate(
        db,
        admin,
        kind=body.kind,
        count=body.count,
        plan_id=body.plan_id,
        amount_cents=body.amount_cents,
        expire_days=body.expire_days,
        ip=client_ip(request),
    )
    db.commit()
    return {"batch_no": batch, "codes": codes}


@router.get("/cardkeys/batches")
def card_batches(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    rows = db.execute(
        select(
            CardKey.batch_no,
            CardKey.kind,
            CardKey.plan_id,
            CardKey.amount_cents,
            func.count(),
            func.count(CardKey.used_by),
            func.min(CardKey.created_at),
        )
        .group_by(CardKey.batch_no, CardKey.kind, CardKey.plan_id, CardKey.amount_cents)
        .order_by(func.min(CardKey.created_at).desc())
    ).all()
    plans = {row.id: row.name for row in db.scalars(select(Plan))}
    return {
        "items": [
            {
                "batch_no": batch,
                "kind": kind,
                "plan": plans.get(plan_id),
                "amount_cents": amount,
                "total": total,
                "used": used,
                "created_at": iso(created),
            }
            for batch, kind, plan_id, amount, total, used, created in rows
        ]
    }


@router.get("/cardkeys")
def cards(batch_no: str, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    rows = db.scalars(select(CardKey).where(CardKey.batch_no == batch_no).order_by(CardKey.id)).all()
    return {
        "items": [
            {
                "id": row.id,
                "code": cardkey.fmt(row.code),
                "used_by": row.used_by,
                "used_at": iso(row.used_at),
                "disabled": row.disabled,
                "expire_at": iso(row.expire_at),
            }
            for row in rows
        ]
    }


@router.post("/cardkeys/disable")
def disable_cards(
    batch_no: str,
    request: Request,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    rows = db.scalars(
        select(CardKey).where(CardKey.batch_no == batch_no, CardKey.used_by.is_(None))
    ).all()
    for row in rows:
        row.disabled = True
    audit(db, admin.id, "cardkey.disable", batch_no, {"count": len(rows)}, client_ip(request))
    db.commit()
    return {"disabled": len(rows)}


@router.get("/agent-rates")
def agent_rates(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    rows = db.scalars(select(AgentRate).order_by(AgentRate.level)).all()
    return {"items": [{"level": row.level, "rate_bp": row.rate_bp, "label": row.label} for row in rows]}


class RatesIn(BaseModel):
    items: list[dict]


@router.put("/agent-rates")
def put_agent_rates(
    body: RatesIn,
    request: Request,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    items = sorted(body.items, key=lambda item: int(item["level"]))
    for item in items:
        level = int(item["level"])
        rate = int(item["rate_bp"])
        if not 0 <= rate <= 9000:
            raise AppError("比例需在 0%–90% 之间")
        row = db.get(AgentRate, level) or AgentRate(level=level)
        row.rate_bp = rate
        row.label = str(item.get("label") or f"{level}级代理")[:20]
        db.add(row)
    audit(db, admin.id, "agent.rates", None, items, client_ip(request))
    db.commit()
    return agent_rates(admin, db)


@router.get("/withdrawals")
def withdrawals(
    status: int | None = None,
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=100),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    stmt = select(Withdrawal)
    if status is not None:
        stmt = stmt.where(Withdrawal.status == status)
    total, rows = _page(db, stmt.order_by(Withdrawal.id.desc()), page, size)
    return {
        "total": total,
        "items": [
            {
                "id": row.id,
                "user_id": row.user_id,
                "amount_cents": row.amount_cents,
                "method": row.method,
                "account": row.account,
                "real_name": row.real_name,
                "status": row.status,
                "status_text": agent_service.W_TEXT.get(row.status),
                "remark": row.remark,
                "created_at": iso(row.created_at),
                "handled_at": iso(row.handled_at),
            }
            for row in rows
        ],
    }


class WithdrawalIn(BaseModel):
    action: Literal["approve", "paid", "reject"]
    remark: str = Field(default="", max_length=200)


@router.post("/withdrawals/{wid}")
def handle_withdrawal(
    wid: int,
    body: WithdrawalIn,
    request: Request,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    row = db.get(Withdrawal, wid)
    if not row:
        raise NotFound("提现记录不存在")
    agent_service.handle_withdraw(db, row, body.action, admin, body.remark, client_ip(request))
    db.commit()
    return {"id": row.id, "status": row.status}


@router.get("/settings")
def settings(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    return site.all_settings(db)


@router.put("/settings/{key}")
def put_setting(
    key: str,
    request: Request,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
    value: Any = Body(...),
):
    if key not in site.DEFAULTS or key in site.PRIVATE_KEYS:
        raise NotFound("设置项不存在")
    default = site.DEFAULTS[key]
    if isinstance(default, dict):
        if not isinstance(value, dict):
            raise AppError("格式不正确")
        value = {name: item for name, item in value.items() if name in default}
        if key not in {"limits", "runner", "risk_words"}:
            for name, item in value.items():
                if isinstance(default[name], bool) and not isinstance(item, bool):
                    raise AppError(f"{name} 需要是开关")
                if isinstance(default[name], int) and not isinstance(default[name], bool):
                    if isinstance(item, bool) or not isinstance(item, int):
                        raise AppError(f"{name} 需要是整数", fields={name: "需要是整数"})
        if key == "platform_switch":
            # 每个平台两组开关，只收布尔值；没写的组按关闭
            for name, item in value.items():
                groups = item.items() if isinstance(item, dict) else [("", None)]
                if any(group not in ("publish", "engage") or not isinstance(flag, bool) for group, flag in groups):
                    raise AppError(f"{name} 的开关格式不正确", fields={name: "publish、engage 需要是开关"})
            value = {name: {"publish": bool(item.get("publish")), "engage": bool(item.get("engage"))} for name, item in value.items()}
        if key == "contact" and value.get("shop_url"):
            if not re.match(r"^https?://\S+$", value["shop_url"].strip()):
                raise AppError("卡密购买链接需要以 http:// 或 https:// 开头")
        if key == "risk":
            merged = {**site.get(db, "risk"), **value}
            notice = merged["notice"]
            version = merged["version"]
            require_ack = merged["require_ack"]
            if not isinstance(notice, str) or not notice.strip():
                raise AppError("风险告知正文不能为空", fields={"notice": "请输入风险告知正文"})
            if len(notice) > 2000:
                raise AppError("风险告知正文不能超过 2000 字", fields={"notice": "最多 2000 字"})
            if isinstance(version, bool) or not isinstance(version, int) or version <= 0:
                raise AppError("风险告知版本需要是正整数", fields={"version": "请输入正整数"})
            if not isinstance(require_ack, bool):
                raise AppError("require_ack 需要是开关", fields={"require_ack": "需要是开关"})
        if key == "qrpay":
            merged = {**site.get(db, "qrpay"), **value}
            for name, label in (("wechat", "微信"), ("alipay", "支付宝")):
                code = merged.get(name)
                if (
                    not isinstance(code, str)
                    or len(code) > 500
                    or (code.strip() and not re.match(r"^\S+$", code.strip()))
                ):
                    raise AppError(f"{label}收款码内容不正确", fields={name: "内容不正确"})
            if merged["enabled"] and not (merged["wechat"].strip() or merged["alipay"].strip()):
                raise AppError("开启前至少要配置一个收款码", fields={"wechat": "请上传收款码"})
        if key == "register":
            merged = {**site.get(db, "register"), **value}
            for name in ("trial_days", "invite_gift_days"):
                item = merged[name]
                if isinstance(item, bool) or not isinstance(item, int) or not 0 <= item <= 30:
                    raise AppError(f"{name} 需要是 0–30 的整数")
    elif isinstance(default, list) and not isinstance(value, list):
        raise AppError("格式不正确")
    out = site.put(db, key, value)
    audit(db, admin.id, "settings.update", key, value, client_ip(request))
    db.commit()
    return out


def _report_rows(db: Session, days: int) -> list[dict]:
    cn = datetime.now(CN_TZ).replace(hour=0, minute=0, second=0, microsecond=0)
    start = (cn - timedelta(days=days - 1, hours=8)).replace(tzinfo=None)
    rows: dict[tuple[str, str], dict] = {}
    for order in db.scalars(
        select(Order).where(Order.paid_at >= start, Order.status.in_([1, 2, 4]))
    ):
        day = (order.paid_at + timedelta(hours=8)).strftime("%Y-%m-%d")
        key = (day, order.pay_channel or "-")
        item = rows.setdefault(
            key,
            {
                "date": day,
                "channel": order.pay_channel or "-",
                "count": 0,
                "paid_cents": 0,
                "refund_cents": 0,
            },
        )
        item["count"] += 1
        item["paid_cents"] += order.paid_cents
    for refund in db.scalars(
        select(Refund).where(Refund.created_at >= start, Refund.status != 2)
    ):
        order = db.get(Order, refund.order_id)
        day = (refund.created_at + timedelta(hours=8)).strftime("%Y-%m-%d")
        key = (day, order.pay_channel or "-")
        item = rows.setdefault(
            key,
            {
                "date": day,
                "channel": order.pay_channel or "-",
                "count": 0,
                "paid_cents": 0,
                "refund_cents": 0,
            },
        )
        item["refund_cents"] += refund.amount_cents
    output = sorted(rows.values(), key=lambda item: (item["date"], item["channel"]), reverse=True)
    for item in output:
        item["net_cents"] = item["paid_cents"] - item["refund_cents"]
        item["channel_name"] = CHANNEL_NAMES.get(item["channel"], item["channel"])
    return output


@router.get("/reports/daily")
def daily_report(
    days: int = Query(30, ge=1, le=366),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    return {"items": _report_rows(db, days)}


@router.get("/reports/orders.csv")
def orders_csv(
    date_from: str,
    date_to: str,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    start = datetime.fromisoformat(date_from) - timedelta(hours=8)
    end = datetime.fromisoformat(date_to) + timedelta(days=1) - timedelta(hours=8)
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["订单号", "用户ID", "类型", "标题", "金额", "实付", "已退", "状态", "渠道"])
    for row in db.scalars(
        select(Order).where(Order.created_at >= start, Order.created_at < end).order_by(Order.id)
    ):
        writer.writerow(
            [
                row.order_no,
                row.user_id,
                row.kind,
                row.title,
                yuan(row.amount_cents),
                yuan(row.paid_cents),
                yuan(row.refunded_cents),
                billing.STATUS_TEXT.get(row.status),
                row.pay_channel or "",
            ]
        )
    return Response(
        "\ufeff" + buf.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"content-disposition": f'attachment; filename="orders-{date_from}-{date_to}.csv"'},
    )


@router.post("/alerts/test")
def test_alert(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    url = (site.get(db, "alerts").get("webhook_url") or "").strip()
    if not url:
        raise AppError("请先填写并保存 Webhook 地址")
    if not notify.post_webhook(url, "告警测试", f"这是一条测试消息，由管理员 {admin.id} 发送。"):
        raise AppError("推送失败，请检查地址")
    return {"ok": True}
