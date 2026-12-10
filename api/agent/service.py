"""代理分销：层级、比例、佣金、结算。

规则（后台“代理设置”可调）：
  - 只有真实付款的订单计佣（余额、卡密、后台加款、模拟支付不计），基数是实付金额
  - nearest：只给买家往上最近的一个代理；diff：级差，往上每个代理拿“自己比例 − 已发出的最高比例”
  - 最多往上找 max_levels 层邀请关系
  - 下级代理比例必须低于上级；佣金 settle_days 天后自动转入余额，不能提现，余额可用于购买套餐
  - 已到账的佣金遇到退款冲回时从余额扣，余额不够的部分记为欠款（users.commission_cents 为负），以后到账的佣金先抵扣
"""
from __future__ import annotations

from datetime import timedelta
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from .. import notify
from ..core import site
from ..core.db import utcnow
from ..core.errors import AppError, Conflict, Forbidden, NotFound
from ..core.security import audit
from ..core.util import yuan
from ..models import AgentRate, Commission, Order, User, Withdrawal, Workspace

PENDING, SETTLED, REVERSED = 1, 2, 4
W_PENDING, W_APPROVED, W_REJECTED, W_PAID = 0, 1, 2, 3
W_TEXT = {W_PENDING: "待审核", W_APPROVED: "已通过，待打款", W_REJECTED: "已驳回", W_PAID: "已打款"}


def level_rate(db: Session, level: int) -> int:
    r = db.get(AgentRate, level)
    return r.rate_bp if r else 0


def rate_of(db: Session, user: User) -> int:
    if not user.agent_level:
        return 0
    return user.agent_rate_bp if user.agent_rate_bp is not None else level_rate(db, user.agent_level)


def upline_agent(db: Session, user: User) -> User | None:
    """往上最近的代理（不含自己）。"""
    cfg = site.get(db, "agent")
    cur, hops = user, 0
    while cur.parent_id and hops < int(cfg["max_levels"]):
        cur = db.get(User, cur.parent_id)
        hops += 1
        if cur is None:
            return None
        if cur.agent_level and cur.status == 1:
            return cur
    return None


# ───────────────────────── 计佣 ─────────────────────────
def create_commissions(db: Session, order: Order) -> list[Commission]:
    cfg = site.get(db, "agent")
    if not cfg["enabled"] or order.paid_cents <= 0:
        return []
    if db.scalar(select(func.count()).select_from(Commission).where(Commission.order_id == order.id)):
        return []
    buyer = db.get(User, order.user_id)
    if buyer is None:
        return []
    settle_at = utcnow() + timedelta(days=int(cfg["settle_days"]))
    out: list[Commission] = []
    paid_rate = 0
    cur, hops = buyer, 0
    while cur.parent_id and hops < int(cfg["max_levels"]):
        cur = db.get(User, cur.parent_id)
        hops += 1
        if cur is None:
            break
        if not cur.agent_level or cur.status != 1:
            continue
        rate = rate_of(db, cur)
        give = rate if cfg["mode"] != "diff" else rate - paid_rate
        if give > 0:
            amount = order.paid_cents * give // 10000
            if amount > 0:
                c = Commission(agent_id=cur.id, from_user_id=buyer.id, order_id=order.id, level=hops, rate_bp=give,
                               base_cents=order.paid_cents, amount_cents=amount, status=PENDING, settle_at=settle_at)
                db.add(c)
                out.append(c)
                notify.send(db, cur.id, "agent", "新佣金", f"下级用户付款 {yuan(order.paid_cents)} 元，"
                            f"你获得佣金 {yuan(amount)} 元，{cfg['settle_days']} 天后自动转入余额。", "/agent",
                            f"comm:{order.id}:{cur.id}")
        paid_rate = max(paid_rate, rate)
        if cfg["mode"] != "diff":
            break
    db.flush()
    return out


def credit_balance(db: Session, user_id: int, amount: int, *, idem_key: str, remark: str) -> int:
    """佣金到账：先抵扣冲回欠款，剩下的转入余额。返回实际进余额的金额。"""
    from ..billing.service import wallet_change
    if amount <= 0:
        return 0
    debt = -min(0, db.scalar(select(User.commission_cents).where(User.id == user_id)) or 0)
    offset = min(debt, amount)
    if offset:
        db.execute(update(User).where(User.id == user_id).values(commission_cents=User.commission_cents + offset))
    rest = amount - offset
    if rest:
        wallet_change(db, user_id, rest, "commission", idem_key=idem_key, ref="commission", remark=remark)
    return rest


def _take_back(db: Session, user_id: int, cut: int) -> None:
    """冲回已到账的佣金：先从余额扣，余额不够的记为欠款。"""
    from ..billing.service import wallet_change
    balance = db.scalar(select(User.balance_cents).where(User.id == user_id)) or 0
    take = min(max(balance, 0), cut)
    if take:
        wallet_change(db, user_id, -take, "commission", ref="commission", remark="下级退款，冲回推广佣金")
    if cut - take:
        db.execute(update(User).where(User.id == user_id).values(commission_cents=User.commission_cents - (cut - take)))


def reverse_commissions(db: Session, order: Order, refund_cents: int) -> None:
    """退款冲回：按退款占实付的比例扣减；已到账余额的从余额扣，不够的记欠款，抵扣以后的佣金。"""
    if refund_cents <= 0 or order.paid_cents <= 0:
        return
    rows = db.scalars(select(Commission).where(Commission.order_id == order.id, Commission.status != REVERSED)).all()
    for c in rows:
        original = c.base_cents * c.rate_bp // 10000
        cut = c.amount_cents if order.refunded_cents >= order.paid_cents else \
            min(c.amount_cents, original * refund_cents // order.paid_cents)
        if cut <= 0:
            continue
        if c.status == SETTLED:
            _take_back(db, c.agent_id, cut)
        c.amount_cents -= cut
        if c.amount_cents <= 0:
            c.status = REVERSED
        notify.send(db, c.agent_id, "agent", "佣金冲回", f"下级订单退款，冲回佣金 {yuan(cut)} 元。", "/agent")
    db.flush()


def settle_due(db: Session) -> int:
    """到期佣金转入余额。"""
    now = utcnow()
    rows = db.scalars(select(Commission).where(Commission.status == PENDING, Commission.settle_at <= now).limit(500)).all()
    n = 0
    for c in rows:
        res = db.execute(update(Commission).where(Commission.id == c.id, Commission.status == PENDING)
                         .values(status=SETTLED, settled_at=now))
        if res.rowcount == 1 and c.amount_cents > 0:
            got = credit_balance(db, c.agent_id, c.amount_cents, idem_key=f"commission:{c.id}",
                                 remark=f"推广佣金到账（订单 {c.order_id}）")
            notify.send(db, c.agent_id, "agent", "佣金已到账", f"推广佣金 {yuan(c.amount_cents)} 元已转入余额"
                        + (f"（其中 {yuan(c.amount_cents - got)} 元抵扣了退款冲回）" if got < c.amount_cents else "")
                        + "，可用于购买套餐。", "/wallet", f"comm-settled:{c.id}")
            n += 1
    db.flush()
    return n


# ───────────────────────── 成为代理 / 设置下级 ─────────────────────────
def apply(db: Session, user: User) -> User:
    cfg = site.get(db, "agent")
    if not cfg["enabled"]:
        raise AppError("暂未开放代理")
    if user.agent_level:
        raise Conflict("你已经是代理")
    up = upline_agent(db, user)
    max_levels = int(cfg["max_levels"])
    if up is not None:
        if up.agent_level >= max_levels:
            raise AppError("上级已是最低一级代理，不能再发展下级代理")
        level = up.agent_level + 1
    else:
        if not cfg["self_apply"]:
            raise AppError("请联系客服开通代理")
        level = max_levels
    user.agent_level = level
    rate = level_rate(db, level)
    if up is not None and rate >= rate_of(db, up):
        rate = max(0, rate_of(db, up) - 100)
        user.agent_rate_bp = rate
    audit(db, user.id, "agent.apply", str(user.id), {"level": level})
    notify.send(db, user.id, "agent", "已成为代理", f"你已成为{level}级代理，佣金比例 {rate_of(db, user) / 100:g}%。", "/agent")
    db.flush()
    return user


def check_rate(db: Session, target: User, rate_bp: int) -> None:
    if rate_bp < 0 or rate_bp > 9000:
        raise AppError("比例需在 0%–90% 之间")
    up = upline_agent(db, target)
    if up is not None and rate_bp >= rate_of(db, up):
        raise AppError(f"比例必须低于上级（{rate_of(db, up) / 100:g}%）")
    downs = db.scalars(select(User).where(User.parent_id == target.id, User.agent_level > 0)).all()
    for d in downs:
        if rate_of(db, d) >= rate_bp:
            raise AppError(f"比例必须高于下级代理 {d.nickname or d.id}（{rate_of(db, d) / 100:g}%）")


def set_downline_rate(db: Session, agent: User, target_id: int, rate_bp: int) -> User:
    target = db.get(User, target_id)
    if not target or target.parent_id != agent.id or not target.agent_level:
        raise NotFound("下级代理不存在")
    check_rate(db, target, rate_bp)
    target.agent_rate_bp = rate_bp
    audit(db, agent.id, "agent.set_rate", str(target.id), {"rate_bp": rate_bp})
    db.flush()
    return target


def promote_downline(db: Session, agent: User, target_id: int) -> User:
    """代理把直属下级用户发展为下一级代理。"""
    if not agent.agent_level:
        raise Forbidden("你还不是代理")
    target = db.get(User, target_id)
    if not target or target.parent_id != agent.id:
        raise NotFound("下级用户不存在")
    if target.agent_level:
        raise Conflict("对方已经是代理")
    if agent.agent_level >= int(site.get(db, "agent")["max_levels"]):
        raise AppError("你是最低一级代理，不能再发展下级代理")
    target.agent_level = agent.agent_level + 1
    if level_rate(db, target.agent_level) >= rate_of(db, agent):
        target.agent_rate_bp = max(0, rate_of(db, agent) - 100)
    notify.send(db, target.id, "agent", "已成为代理", f"你已成为{target.agent_level}级代理。", "/agent")
    db.flush()
    return target


# ───────────────────────── 统计 ─────────────────────────
def first_published(db: Session, user_ids: list[int] | None = None, *, parent_id: int | None = None) -> dict[int, Any]:
    """这些用户各自发出第一条内容的时间（发布记录里最早一条已发布的）。没发过的不在结果里。

    「用起来了」就按这个算：注册了、搭了团队都不算，真的发出去一条才算。按 user_ids 或者某人的直属下级查。
    """
    from ..content import consts as content_consts
    from ..content.models import Publication

    q = (select(Workspace.owner_id, func.min(Publication.published_at))
         .join(Publication, Publication.workspace_id == Workspace.id)
         .where(Publication.state == content_consts.PUB_PUBLISHED, Publication.published_at.is_not(None)))
    if user_ids is not None:
        if not user_ids:
            return {}
        q = q.where(Workspace.owner_id.in_(user_ids))
    if parent_id is not None:
        q = q.join(User, User.id == Workspace.owner_id).where(User.parent_id == parent_id)
    return {int(owner): at for owner, at in db.execute(q.group_by(Workspace.owner_id)).all()}


def summary(db: Session, user: User) -> dict:
    cfg = site.get(db, "agent")
    direct = db.scalar(select(func.count()).select_from(User).where(User.parent_id == user.id)) or 0
    active = len(first_published(db, parent_id=user.id)) if direct else 0
    direct_agents = db.scalar(select(func.count()).select_from(User).where(User.parent_id == user.id, User.agent_level > 0)) or 0
    pending = db.scalar(select(func.coalesce(func.sum(Commission.amount_cents), 0)).where(
        Commission.agent_id == user.id, Commission.status == PENDING)) or 0
    settled = db.scalar(select(func.coalesce(func.sum(Commission.amount_cents), 0)).where(
        Commission.agent_id == user.id, Commission.status == SETTLED)) or 0
    has_withdrawals = bool(db.scalar(select(func.count()).select_from(Withdrawal).where(Withdrawal.user_id == user.id)))
    up = upline_agent(db, user)
    return {"enabled": cfg["enabled"], "is_agent": bool(user.agent_level), "level": user.agent_level,
            "rate_bp": rate_of(db, user), "invite_code": user.invite_code, "direct_users": direct, "active_users": active,
            "direct_agents": direct_agents, "pending_cents": int(pending), "settled_cents": int(settled),
            "total_cents": int(pending) + int(settled), "debt_cents": max(0, -user.commission_cents),
            "balance_cents": user.balance_cents, "has_withdrawals": has_withdrawals, "settle_days": int(cfg["settle_days"]),
            "max_levels": int(cfg["max_levels"]), "mode": cfg["mode"], "can_apply": cfg["enabled"] and not user.agent_level
            and (up is not None and up.agent_level < int(cfg["max_levels"]) or up is None and cfg["self_apply"]),
            "upline_rate_bp": rate_of(db, up) if up else None,
            "invite_gift_days": int(site.get(db, "register")["invite_gift_days"])}


# ───────────────────────── 提现（已停用，只处理停用前提交的申请） ─────────────────────────
def handle_withdraw(db: Session, w: Withdrawal, action: str, admin: User, remark: str = "", ip: str | None = None) -> Withdrawal:
    now = utcnow()
    if action == "approve" and w.status == W_PENDING:
        w.status = W_APPROVED
    elif action == "paid" and w.status in (W_PENDING, W_APPROVED):
        w.status = W_PAID
        notify.send(db, w.user_id, "agent", "提现已打款", f"提现 {yuan(w.amount_cents)} 元已打款，请查收。", "/agent")
    elif action == "reject" and w.status in (W_PENDING, W_APPROVED):
        w.status = W_REJECTED
        credit_balance(db, w.user_id, w.amount_cents, idem_key=f"withdraw:{w.id}:reject", remark="提现驳回，佣金转入余额")
        notify.send(db, w.user_id, "agent", "提现被驳回", f"提现 {yuan(w.amount_cents)} 元被驳回：{remark or '请联系客服'}，"
                    "金额已转入余额，可用于购买套餐。", "/wallet")
    else:
        raise Conflict("当前状态不能执行这个操作")
    w.admin_id, w.remark, w.handled_at = admin.id, (remark or w.remark or "")[:200], now
    audit(db, admin.id, f"withdraw.{action}", str(w.id), {"amount": w.amount_cents, "remark": remark}, ip)
    db.flush()
    return w
