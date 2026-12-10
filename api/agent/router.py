from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..core.db import get_db
from ..core.errors import AppError, Forbidden
from ..core.security import audit, client_ip, current_user
from ..core.util import iso, mask_phone
from ..models import Commission, Order, User, Withdrawal
from . import service

router = APIRouter(prefix="/api/v1/agent", tags=["agent"])

C_TEXT = {service.PENDING: "待结算", service.SETTLED: "已转入余额", service.REVERSED: "已冲回"}


def _need_agent(user: User) -> None:
    if not user.agent_level:
        raise Forbidden("你还不是代理", code="not_agent")


def withdrawal_out(w: Withdrawal) -> dict:
    acct = w.account
    masked = acct[:3] + "****" + acct[-4:] if len(acct) > 8 else acct
    return {"id": w.id, "amount_cents": w.amount_cents, "method": w.method, "account": masked, "real_name": w.real_name,
            "status": w.status, "status_text": service.W_TEXT.get(w.status, ""), "remark": w.remark,
            "created_at": iso(w.created_at), "handled_at": iso(w.handled_at)}


@router.get("")
def summary(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return service.summary(db, user)


@router.post("/apply")
def apply(request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    service.apply(db, user)
    db.commit()
    return service.summary(db, user)


@router.get("/downlines")
def downlines(page: int = Query(1, ge=1), size: int = Query(20, ge=1, le=50), user: User = Depends(current_user),
              db: Session = Depends(get_db)):
    q = select(User).where(User.parent_id == user.id)
    total = db.scalar(select(func.count()).select_from(q.subquery())) or 0
    rows = db.scalars(q.order_by(User.id.desc()).offset((page - 1) * size).limit(size)).all()
    first = service.first_published(db, [u.id for u in rows])
    items = []
    for u in rows:
        contrib = db.scalar(select(func.coalesce(func.sum(Commission.amount_cents), 0)).where(
            Commission.agent_id == user.id, Commission.from_user_id == u.id, Commission.status != service.REVERSED)) or 0
        paid = db.scalar(select(func.coalesce(func.sum(Order.paid_cents), 0)).where(
            Order.user_id == u.id, Order.status.in_([1, 4]),
            Order.pay_channel.notin_(["balance", "cardkey", "admin", "mock", "invite"]))) or 0
        items.append({"id": u.id, "name": u.nickname or mask_phone(u.phone) or u.username, "joined_at": iso(u.created_at),
                      "agent_level": u.agent_level, "rate_bp": service.rate_of(db, u) if u.agent_level else None,
                      "paid_cents": int(paid), "commission_cents": int(contrib),
                      # 发出第一条内容才算真的用起来了（契约里启动清单的最后一步）
                      "activated": u.id in first, "first_published_at": iso(first.get(u.id))})
    return {"total": total, "page": page, "items": items}


@router.post("/downlines/{uid}/promote")
def promote(uid: int, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    _need_agent(user)
    t = service.promote_downline(db, user, uid)
    audit(db, user.id, "agent.promote", str(uid), None, client_ip(request))
    db.commit()
    return {"id": t.id, "agent_level": t.agent_level, "rate_bp": service.rate_of(db, t)}


class RateIn(BaseModel):
    rate_bp: int = Field(ge=0, le=9000)


@router.patch("/downlines/{uid}/rate")
def set_rate(uid: int, body: RateIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    _need_agent(user)
    t = service.set_downline_rate(db, user, uid, body.rate_bp)
    db.commit()
    return {"id": t.id, "rate_bp": service.rate_of(db, t)}


@router.get("/commissions")
def commissions(page: int = Query(1, ge=1), size: int = Query(20, ge=1, le=50), user: User = Depends(current_user),
                db: Session = Depends(get_db)):
    q = select(Commission).where(Commission.agent_id == user.id)
    total = db.scalar(select(func.count()).select_from(q.subquery())) or 0
    rows = db.scalars(q.order_by(Commission.id.desc()).offset((page - 1) * size).limit(size)).all()
    items = []
    for c in rows:
        u = db.get(User, c.from_user_id)
        items.append({"id": c.id, "from": (u.nickname or mask_phone(u.phone) or u.username) if u else "-",
                      "level": c.level, "rate_bp": c.rate_bp, "base_cents": c.base_cents, "amount_cents": c.amount_cents,
                      "status": c.status, "status_text": C_TEXT.get(c.status, ""), "settle_at": iso(c.settle_at),
                      "created_at": iso(c.created_at)})
    return {"total": total, "page": page, "items": items}


@router.get("/withdrawals")
def withdrawals(user: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = db.scalars(select(Withdrawal).where(Withdrawal.user_id == user.id).order_by(Withdrawal.id.desc()).limit(100))
    return {"items": [withdrawal_out(w) for w in rows]}


@router.post("/withdrawals")
@router.post("/to-balance")
def withdraw_closed():
    raise AppError("推广佣金已改为到期自动转入余额，不再支持提现；余额可用于购买套餐", code="withdraw_closed")
