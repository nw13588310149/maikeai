from __future__ import annotations
import json
from typing import Literal
from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from .. import notify
from ..core import site
from ..core.db import get_db, utcnow
from ..core.errors import Conflict, NotFound
from ..core.ratelimit import limiter
from ..core.security import audit, client_ip, current_user, optional_user
from ..core.util import iso, yuan
from ..models import Order, Plan, RechargePackage, User, WalletLedger
from ..payments import scene as scene_mod
from ..payments import service as pay
from . import cardkey, service
router = APIRouter(prefix='/api/v1', tags=['billing'])

def plan_out(p: Plan, used: int | None = None) -> dict:
    out = {
        "id": p.id, "code": p.code, "name": p.name, "days": p.days,
        "price_cents": p.price_cents, "original_cents": p.original_cents,
        "badge": p.badge, "description": p.description,
        "limit_per_user": p.limit_per_user,
        "per_day_cents": round(p.price_cents / max(p.days, 1)),
        "starts_at": iso(p.starts_at), "ends_at": iso(p.ends_at),
        "tier": p.tier, "local_seats": p.local_seats,
        "cloud_seats": p.cloud_seats, "ai_units": p.ai_units,
        "features": p.features or [],
    }
    if used is not None and p.limit_per_user:
        out['limit_reached'] = used >= p.limit_per_user
    return out

def order_out(db: Session, o: Order, detail: bool = False) -> dict:
    out = {
        "order_no": o.order_no, "kind": o.kind, "title": o.title,
        "amount_cents": o.amount_cents, "bonus_cents": o.bonus_cents,
        "paid_cents": o.paid_cents, "refunded_cents": o.refunded_cents,
        "status": o.status, "status_text": service.STATUS_TEXT.get(o.status, ""),
        "pay_channel": o.pay_channel, "pay_method": o.pay_method, "days": o.days,
        "workspace_id": o.workspace_id, "meta": o.meta,
        "created_at": iso(o.created_at), "paid_at": iso(o.paid_at),
        "expire_at": iso(o.expire_at), "closed_at": iso(o.closed_at),
    }
    if detail and o.status == service.PENDING and o.pay_action:
        out['pay_action'] = json.loads(o.pay_action)
        out['transfer_code'] = o.transfer_code
        out['claimed_paid_at'] = iso(o.claimed_paid_at)
    return out

def own_order(db: Session, user: User, no: str) -> Order:
    o = db.scalar(select(Order).where(Order.order_no == no))
    if not o or o.user_id != user.id:
        raise NotFound('订单不存在')
    return o

@router.get('/plans')
def plans(user: User | None=Depends(optional_user), db: Session=Depends(get_db)):
    now = utcnow()
    rows = db.scalars(select(Plan).where(Plan.enabled.is_(True)).order_by(Plan.sort_order, Plan.days))
    return {
        "items": [
            plan_out(p, service.plan_used(db, user.id, p.id) if user and p.limit_per_user else None)
            for p in rows if service.on_sale(p, now)
        ]
    }

@router.get('/recharge-packages')
def packages(db: Session=Depends(get_db)):
    cfg = site.get(db, 'billing')
    rows = db.scalars(select(RechargePackage).where(RechargePackage.enabled.is_(True)).order_by(RechargePackage.sort_order))
    return {
        "enabled": cfg["recharge_enabled"],
        "min_cents": cfg["min_recharge_cents"],
        "max_cents": cfg["max_recharge_cents"],
        "manual_pay": pay.manual_only(db),
        "items": [
            {"id": p.id, "amount_cents": p.amount_cents, "bonus_cents": p.bonus_cents}
            for p in rows
        ],
    }

class OrderIn(BaseModel):
    kind: Literal['plan', 'recharge']
    plan_id: int | None = None
    package_id: int | None = None
    amount_cents: int | None = Field(default=None, ge=1)
    meta: dict | None = None

@router.post('/orders')
def create(body: OrderIn, request: Request, user: User=Depends(current_user), db: Session=Depends(get_db)):
    limiter.hit(f'order:{user.id}', 20, 600)
    o = service.create_order(db, user, service.OrderRequest(**body.model_dump()), client_ip(request))
    db.commit()
    return order_out(db, o, True)

@router.get('/orders')
def orders(
    status: int | None = None,
    kind: str | None = None,
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=100),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    q = select(Order).where(Order.user_id == user.id)
    if status is not None:
        q = q.where(Order.status == status)
    if kind:
        q = q.where(Order.kind == kind)
    total = db.scalar(select(func.count()).select_from(q.subquery())) or 0
    rows = db.scalars(q.order_by(Order.id.desc()).offset((page - 1) * size).limit(size))
    return {"total": total, "page": page, "items": [order_out(db, o) for o in rows]}

@router.get('/orders/{no}')
def get_order(no: str, user: User=Depends(current_user), db: Session=Depends(get_db)):
    o = own_order(db, user, no)
    # 支付宝 vibe pay 次数包没有异步回调，收银台每 3 秒轮询此接口时自动查单核销，避免干等后台定时任务
    if o.status == service.PENDING and o.pay_channel == "alipayVibe" and o.merchant_id:
        if o.last_query_at is None or (utcnow() - o.last_query_at).total_seconds() >= 3:
            pay.query_and_settle(db, o)
            db.refresh(o)
    return order_out(db, o, True)

@router.post('/orders/{no}/cancel')
def cancel(no: str, user: User=Depends(current_user), db: Session=Depends(get_db)):
    o = own_order(db, user, no)
    if o.status != service.PENDING:
        raise Conflict('订单状态已变化')
    if o.claimed_paid_at:
        raise Conflict("你已提交付款，客服正在核对，不能取消；如有疑问请联系客服")
    pay.close_with_remote(db, o, 'user_cancel')
    return order_out(db, o, True)

def _scene(
    request: Request,
    hint: str | None,
    return_url: str = "",
    openid_token: str | None = None,
):
    openid = None
    if openid_token:
        from ..payments.router import read_openid_token
        openid = read_openid_token(openid_token)
    return scene_mod.detect(request.headers.get('user-agent', ''), hint, client_ip(request), openid, return_url)

@router.get('/orders/{no}/pay-options')
def options(no: str, request: Request, scene: str | None=None, user: User=Depends(current_user), db: Session=Depends(get_db)):
    o = own_order(db, user, no)
    sc = _scene(request, scene)
    return {'scene': sc.kind, 'order': order_out(db, o, True), 'options': pay.options(db, user, o, sc)}

class PayIn(BaseModel):
    pay_type: Literal['alipay', 'wechat', 'bank', 'balance']
    scene: str | None = None
    return_url: str = ''
    openid_token: str | None = None

@router.post('/orders/{no}/pay')
def start(no: str, body: PayIn, request: Request, user: User=Depends(current_user), db: Session=Depends(get_db)):
    o = own_order(db, user, no)
    out = pay.start(db, user, o, body.pay_type, _scene(request, body.scene, body.return_url, body.openid_token))
    db.refresh(o)
    out['order'] = order_out(db, o, True)
    return out

@router.post('/orders/{no}/check')
def check(no: str, user: User=Depends(current_user), db: Session=Depends(get_db)):
    o = own_order(db, user, no)
    if o.status == service.PENDING:
        pay.query_and_settle(db, o)
        db.refresh(o)
    return order_out(db, o, True)


@router.post("/orders/{no}/claim-transfer")
def claim_transfer(
    no: str,
    request: Request,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    o = own_order(db, user, no)
    if o.status != service.PENDING or o.pay_channel not in service.MANUAL_CHANNELS:
        raise Conflict("只有待支付的转账或扫码订单可以提交")
    if not o.claimed_paid_at:
        plan = db.get(Plan, o.plan_id) if o.plan_id else None
        if plan:
            service.check_plan_limit(db, user.id, plan, exclude_order_id=o.id)
        o.claimed_paid_at = utcnow()
        if o.pay_channel == "qrpay":
            via = {"wechat": "微信", "alipay": "支付宝"}.get(o.pay_method or "", "")
            title = "扫码付款待核对"
            body = f"订单 {o.order_no}（{via}收款码 {yuan(o.amount_cents)} 元，备注码 {o.transfer_code}）"
        else:
            title = "转账待核对"
            body = f"订单 {o.order_no}（{yuan(o.amount_cents)} 元，附言 {o.transfer_code}）"
        notify.notify_staff(
            db,
            title,
            body + "用户已提交付款，请核对到账后确认。",
            f"/admin/orders?q={o.order_no}",
            f"claim:{o.order_no}",
        )
        audit(db, user.id, "order.claim_transfer", o.order_no, None, client_ip(request))
        db.commit()
    return order_out(db, o, True)


@router.get('/wallet')
def wallet(page: int=1, size: int=20, user: User=Depends(current_user), db: Session=Depends(get_db)):
    q = select(WalletLedger).where(WalletLedger.user_id == user.id)
    total = db.scalar(select(func.count()).select_from(q.subquery())) or 0
    rows = db.scalars(q.order_by(WalletLedger.id.desc()).offset((page - 1) * size).limit(size))
    cfg = site.get(db, "billing")
    return {
        "balance_cents": user.balance_cents,
        "commission_cents": user.commission_cents,
        "recharge_enabled": cfg["recharge_enabled"],
        "balance_pay_enabled": cfg["balance_pay_enabled"],
        "total": total,
        "page": page,
        "items": [
            {
                "id": r.id, "delta_cents": r.delta_cents,
                "balance_after": r.balance_after, "kind": r.kind,
                "ref": r.ref, "remark": r.remark, "created_at": iso(r.created_at),
            }
            for r in rows
        ],
    }

class RedeemIn(BaseModel):
    code: str = Field(min_length=8, max_length=40)

@router.post('/cardkey/redeem')
def redeem(body: RedeemIn, request: Request, user: User=Depends(current_user), db: Session=Depends(get_db)):
    o = cardkey.redeem(db, user, body.code)
    audit(db, user.id, 'cardkey.redeem', o.order_no, None, client_ip(request))
    db.commit()
    service.after_paid(o.id)
    return order_out(db, o, True)

@router.get('/billing/config')
def config(db: Session=Depends(get_db)):
    cfg = site.get(db, 'billing')
    return {
        "order_timeout_minutes": cfg["order_timeout_minutes"],
        "balance_pay_enabled": cfg["balance_pay_enabled"],
        "recharge_enabled": cfg["recharge_enabled"],
        "bank_enabled": bool(site.get(db, "bank")["enabled"]),
    }
