"""订单、钱包与工作区订阅。"""
from __future__ import annotations
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta
from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from .. import notify
from ..core import site
from ..core.db import utcnow
from ..core.errors import AppError, Conflict, NotFound
from ..core.security import audit
from ..core.util import new_order_no, yuan
from ..models import Order, Plan, RechargePackage, User, WalletLedger, Workspace
from ..workspaces.service import apply_plan, get_or_create_workspace, is_active, subscription_of
log = logging.getLogger('billing')
PENDING, PAID, REFUNDED, CLOSED, PART_REFUNDED = (0, 1, 2, 3, 4)
STATUS_TEXT = {0: '待支付', 1: '已支付', 2: '已退款', 3: '已关闭', 4: '部分退款'}
INVITE_CHANNEL = 'invite'
NO_COMMISSION_CHANNELS = {'balance', 'admin', 'cardkey', 'mock', INVITE_CHANNEL}
MANUAL_CHANNELS = ('bank', 'qrpay')
PLAN_RESET_REF = 'reset-'

class InsufficientBalance(AppError):
    code = 'insufficient_balance'

def wallet_change(
    db: Session,
    user_id: int,
    delta: int,
    kind: str,
    *,
    idem_key: str | None = None,
    ref: str | None = None,
    remark: str | None = None,
) -> WalletLedger | None:
    """改余额并记流水；幂等键重复时不重复入账。"""
    if idem_key and db.scalar(select(WalletLedger.id).where(WalletLedger.idem_key == idem_key)):
        return None
    try:
        with db.begin_nested():
            res = db.execute(
                update(User)
                .where(User.id == user_id, User.balance_cents + delta >= 0)
                .values(balance_cents=User.balance_cents + delta)
            )
            if res.rowcount != 1:
                raise InsufficientBalance('余额不足')
            row = WalletLedger(
                user_id=user_id,
                delta_cents=delta,
                balance_after=db.scalar(select(User.balance_cents).where(User.id == user_id)),
                kind=kind,
                idem_key=idem_key,
                ref=ref,
                remark=remark,
            )
            db.add(row)
            db.flush()
    except IntegrityError:
        return None
    return row

@dataclass
class OrderRequest:
    kind: str
    plan_id: int | None = None
    package_id: int | None = None
    amount_cents: int | None = None
    meta: dict | None = None

def _timeout(db: Session) -> timedelta:
    return timedelta(minutes=int(site.get(db, 'billing')['order_timeout_minutes']))

def plan_used(
    db: Session,
    user_id: int,
    plan_id: int,
    exclude_order_id: int | None = None,
) -> int:
    q = select(func.count()).select_from(Order).where(
        Order.user_id == user_id,
        Order.plan_id == plan_id,
        or_(
            Order.status.in_([PAID, PART_REFUNDED]),
            and_(Order.status == PENDING, Order.claimed_paid_at.is_not(None)),
        ),
    )
    reset_at = db.scalar(
        select(func.max(WalletLedger.created_at)).where(
            WalletLedger.user_id == user_id,
            WalletLedger.kind == "admin",
            WalletLedger.ref.like(PLAN_RESET_REF + "%"),
        )
    )
    if reset_at is not None:
        q = q.where(Order.created_at > reset_at)
    if exclude_order_id:
        q = q.where(Order.id != exclude_order_id)
    return db.scalar(q) or 0

def on_sale(plan: Plan, now: datetime | None = None) -> bool:
    now = now or utcnow()
    return (
        plan.enabled
        and (plan.starts_at is None or plan.starts_at <= now)
        and (plan.ends_at is None or now < plan.ends_at)
    )

def check_plan_limit(
    db: Session,
    user_id: int,
    plan: Plan,
    exclude_order_id: int | None = None,
) -> None:
    if plan.limit_per_user and plan_used(db, user_id, plan.id, exclude_order_id) >= plan.limit_per_user:
        raise AppError(f'“{plan.name}”每个账号限购 {plan.limit_per_user} 次，你已经买过了', code='plan_limit')

def create_order(
    db: Session,
    user: User,
    req: OrderRequest,
    client_ip: str | None = None,
) -> Order:
    now = utcnow()
    ws = get_or_create_workspace(db, user)
    pending = db.scalar(
        select(func.count()).select_from(Order).where(
            Order.user_id == user.id,
            Order.status == PENDING,
            Order.expire_at > now,
        )
    ) or 0
    if pending >= 10:
        raise AppError('待支付订单太多', code='too_many_pending')
    if req.kind == 'plan':
        p = db.get(Plan, req.plan_id) if req.plan_id else None
        if not p or not p.enabled:
            raise NotFound('套餐不存在或已下架')
        if not on_sale(p, now):
            raise AppError(f'“{p.name}”不在活动时间内', code='plan_not_on_sale')
        check_plan_limit(db, user.id, p)
        sub = subscription_of(db, ws.id)
        if is_active(sub) and p.tier < sub.tier:
            raise AppError('当前套餐到期后才能购买更低档的套餐', code='plan_downgrade')
        o = Order(
            order_no=new_order_no(), user_id=user.id, workspace_id=ws.id,
            kind="plan", title=p.name, plan_id=p.id, days=p.days,
            meta=req.meta, amount_cents=p.price_cents, client_ip=client_ip,
            expire_at=now + _timeout(db),
        )
    elif req.kind == 'recharge':
        cfg = site.get(db, 'billing')
        bonus = 0
        if not cfg['recharge_enabled']:
            raise AppError('暂未开放充值', code='recharge_closed')
        if req.package_id:
            pkg = db.get(RechargePackage, req.package_id)
            if not pkg or not pkg.enabled:
                raise NotFound('充值档位不存在')
            amount, bonus = (pkg.amount_cents, pkg.bonus_cents)
        else:
            amount = int(req.amount_cents or 0)
            if amount < cfg['min_recharge_cents'] or amount > cfg['max_recharge_cents']:
                raise AppError('充值金额超出范围', fields={'amount_cents': '金额超出范围'})
        o = Order(
            order_no=new_order_no("R"), user_id=user.id, workspace_id=ws.id,
            kind="recharge", title=f"余额充值 {yuan(amount)} 元",
            amount_cents=amount, bonus_cents=bonus, meta=req.meta,
            client_ip=client_ip, expire_at=now + _timeout(db),
        )
    else:
        raise AppError('不支持的订单类型')
    db.add(o)
    db.flush()
    return o

def close_order(db: Session, order: Order, reason: str = "timeout") -> bool:
    res = db.execute(
        update(Order)
        .where(Order.id == order.id, Order.status == PENDING)
        .values(status=CLOSED, closed_at=utcnow(), remark=reason)
    )
    db.flush()
    db.refresh(order)
    return res.rowcount == 1

def _fulfil(db: Session, order: Order):
    """发放套餐权益或充值余额。"""
    if order.kind == 'recharge':
        wallet_change(
            db, order.user_id, order.amount_cents, "recharge",
            idem_key=f"order:{order.order_no}:recharge",
            ref=order.order_no, remark=order.title,
        )
        if order.bonus_cents:
            wallet_change(
                db, order.user_id, order.bonus_cents, "bonus",
                idem_key=f"order:{order.order_no}:bonus",
                ref=order.order_no, remark="充值赠送",
            )
        return None
    if order.kind == 'plan':
        ws_id = order.workspace_id or get_or_create_workspace(db, db.get(User, order.user_id)).id
        p = db.get(Plan, order.plan_id)
        if not p:
            raise AppError('套餐不存在')
        sub = apply_plan(db, db.get(Workspace, ws_id), p, order.days)
        title = "邀请奖励到账" if order.pay_channel == INVITE_CHANNEL else "购买成功"
        notify.send(
            db, order.user_id, "billing", title,
            f"{order.title}已生效。", "/", f"paid:{order.order_no}",
        )
        return sub
    raise AppError('暂不支持该订单类型')

def mark_paid(
    db: Session,
    order_no: str,
    paid_cents: int,
    *,
    channel: str,
    trade_no: str | None = None,
    actor_id: int | None = None,
) -> tuple[Order, bool]:
    o = db.scalar(select(Order).where(Order.order_no == order_no))
    if not o:
        raise NotFound(f'订单不存在：{order_no}')
    if paid_cents != o.amount_cents:
        o.amount_mismatch = True
        db.flush()
        return (o, False)
    res = db.execute(
        update(Order)
        .where(Order.id == o.id, Order.status.in_([PENDING, CLOSED]))
        .values(
            status=PAID,
            paid_cents=paid_cents,
            paid_at=utcnow(),
            pay_channel=channel,
            channel_trade_no=trade_no or Order.channel_trade_no,
        )
    )
    db.flush()
    db.refresh(o)
    if res.rowcount != 1:
        return (o, False)
    _fulfil(db, o)
    audit(db, actor_id, 'order.paid', order_no, {'channel': channel, 'amount': paid_cents})
    return (o, True)

def after_paid(order_id: int) -> None:
    from ..agent import service as agent_service
    from ..core.db import session_scope
    try:
        with session_scope() as db:
            o = db.get(Order, order_id)
            if o and o.pay_channel not in NO_COMMISSION_CHANNELS:
                agent_service.create_commissions(db, o)
    except Exception:
        log.exception('计佣失败 order=%s', order_id)

def grant_invite_gift(db: Session, inviter: User, invitee: User, days: int) -> list[int]:
    if days <= 0:
        return []
    ids = []
    for user, title in ((invitee, '邀请码注册赠送'), (inviter, '邀请好友赠送')):
        ws = get_or_create_workspace(db, user)
        sub = subscription_of(db, ws.id)
        p = db.get(Plan, sub.plan_id) if sub else db.scalar(select(Plan).where(Plan.code == 'trial'))
        if not p:
            continue
        o = Order(
            order_no=new_order_no("I"),
            user_id=user.id,
            workspace_id=ws.id,
            kind="plan",
            title=title,
            plan_id=p.id,
            days=days,
            amount_cents=0,
            expire_at=utcnow(),
            pay_method=INVITE_CHANNEL,
        )
        db.add(o)
        db.flush()
        mark_paid(db, o.order_no, 0, channel=INVITE_CHANNEL, trade_no=f'INVITE{o.id}')
        ids.append(o.id)
    return ids

def pay_with_balance(db: Session, order: Order, user: User) -> Order:
    if order.status != PENDING:
        raise Conflict('订单状态已变化，请刷新')
    if order.kind == 'recharge':
        raise AppError('充值订单不能用余额支付')
    wallet_change(
        db,
        user.id,
        -order.amount_cents,
        "purchase",
        idem_key=f"order:{order.order_no}:balance",
        ref=order.order_no,
        remark=order.title,
    )
    order.pay_method = 'balance'
    return mark_paid(db, order.order_no, order.amount_cents, channel='balance', trade_no=f'BAL{order.id}')[0]
