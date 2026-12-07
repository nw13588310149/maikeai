from __future__ import annotations
from datetime import timedelta
from sqlalchemy import select, update
from sqlalchemy.orm import Session
from ..core.crypto import random_code
from ..core.db import utcnow
from ..core.errors import AppError, NotFound
from ..core.ratelimit import limiter
from ..core.security import audit
from ..core.util import new_order_no, yuan
from ..models import CardKey, Order, Plan, User
from ..workspaces.service import get_or_create_workspace, is_active, subscription_of
from . import service as billing
ALPHABET = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789'

def normalize(code: str) -> str:
    return ''.join((ch for ch in (code or '').upper() if ch.isalnum()))

def fmt(code: str) -> str:
    return '-'.join((code[i:i + 4] for i in range(0, len(code), 4)))

def generate(
    db: Session,
    admin: User,
    *,
    kind: str,
    count: int,
    plan_id: int | None = None,
    amount_cents: int = 0,
    expire_days: int = 0,
    ip: str | None = None,
) -> tuple[str, list[str]]:
    """批量生成套餐卡或余额卡，并记录审计日志。"""
    if not 1 <= count <= 1000:
        raise AppError('一次最多生成 1000 张')
    if kind == 'plan' and (not db.get(Plan, plan_id)):
        raise NotFound('套餐不存在')
    if kind == 'balance' and amount_cents <= 0:
        raise AppError('面额需大于 0')
    if kind not in ('plan', 'balance'):
        raise AppError('卡密类型不正确')
    batch = new_order_no('K')
    expire = utcnow() + timedelta(days=expire_days) if expire_days > 0 else None
    codes = []
    while len(codes) < count:
        c = random_code(16, ALPHABET)
        if c not in codes:
            codes.append(c)
    for c in codes:
        db.add(CardKey(
            code=c,
            kind=kind,
            plan_id=plan_id if kind == "plan" else None,
            amount_cents=amount_cents if kind == "balance" else 0,
            batch_no=batch,
            expire_at=expire,
        ))
    audit(
        db,
        admin.id,
        "cardkey.generate",
        batch,
        {
            "kind": kind,
            "count": len(codes),
            "plan_id": plan_id,
            "amount_cents": amount_cents,
        },
        ip,
    )
    db.flush()
    return (batch, [fmt(c) for c in codes])

def redeem(db: Session, user: User, raw_code: str) -> Order:
    limiter.hit(f'cardkey:{user.id}', 10, 600)
    code = normalize(raw_code)
    card = db.scalar(select(CardKey).where(CardKey.code == code))
    if not card or card.disabled:
        raise AppError('卡密不正确', code='cardkey_invalid')
    if card.used_by:
        raise AppError('这张卡密已经被使用', code='cardkey_used')
    if card.expire_at and card.expire_at <= utcnow():
        raise AppError('这张卡密已过期', code='cardkey_expired')
    changed = db.execute(
        update(CardKey)
        .where(CardKey.id == card.id, CardKey.used_by.is_(None))
        .values(used_by=user.id, used_at=utcnow())
    )
    if changed.rowcount != 1:
        raise AppError('这张卡密已经被使用', code='cardkey_used')
    ws = get_or_create_workspace(db, user)
    if card.kind == 'plan':
        p = db.get(Plan, card.plan_id)
        if not p:
            raise AppError('卡密对应的套餐已不存在，请联系客服')
        sub = subscription_of(db, ws.id)
        if is_active(sub) and p.tier < sub.tier:
            raise AppError('当前套餐到期后才能兑换更低档套餐，请在当前套餐到期后再试', code='plan_downgrade')
        o = Order(
            order_no=new_order_no("C"), user_id=user.id, workspace_id=ws.id,
            kind="plan", title=f"卡密兑换·{p.name}", plan_id=p.id, days=p.days,
            amount_cents=p.price_cents, expire_at=utcnow(),
            pay_method="cardkey", remark=fmt(code),
        )
    else:
        o = Order(
            order_no=new_order_no("C"), user_id=user.id, workspace_id=ws.id,
            kind="recharge", title=f"卡密兑换 {yuan(card.amount_cents)} 元",
            amount_cents=card.amount_cents, expire_at=utcnow(),
            pay_method="cardkey", remark=fmt(code),
        )
    db.add(o)
    db.flush()
    billing.mark_paid(
        db,
        o.order_no,
        o.amount_cents,
        channel="cardkey",
        trade_no=f"CARD{card.id}",
        actor_id=user.id,
    )
    db.refresh(o)
    return o
