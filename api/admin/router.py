from __future__ import annotations
import json
from datetime import datetime, timedelta, timezone
from typing import Any
from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session
from ..billing import service as billing
from ..agent import service as agent_service
from ..billing.router import plan_out
from ..core.db import get_db, utcnow
from ..core.errors import AppError, Conflict, NotFound
from ..core.security import audit, client_ip, require_admin, require_staff
from ..core.util import CN_TZ, iso, mask_phone
from ..mk import hooks
from ..models import AuditLog, CronLog, Order, Refund, Plan, User, Withdrawal, Workspace, WorkspaceSubscription
from ..workspaces.router import workspace_out
from ..workspaces.service import apply_plan, is_active, subscription_of
router = APIRouter(prefix='/api/v1/admin', tags=['admin'])

def _page(db: Session, q: Any, page: int, size: int) -> tuple[int, list]:
    return (db.scalar(select(func.count()).select_from(q.subquery())) or 0, db.scalars(q.offset((page - 1) * size).limit(size)).all())

def _day_start() -> datetime:
    cn = datetime.now(CN_TZ).replace(hour=0, minute=0, second=0, microsecond=0)
    return (cn - timedelta(hours=8)).replace(tzinfo=None)

@router.get('/dashboard')
def dashboard(staff: User=Depends(require_staff), db: Session=Depends(get_db)):
    today = _day_start()
    days = [(_day_start() - timedelta(days=offset)).strftime("%Y-%m-%d") for offset in range(13, -1, -1)]
    mk = hooks.admin_dashboard(db, days)
    real = Order.pay_channel.notin_(list(billing.NO_COMMISSION_CHANNELS))
    paid = db.scalar(
        select(func.coalesce(func.sum(Order.paid_cents), 0)).where(
            Order.paid_at >= today, Order.status.in_([1, 2, 4]), real
        )
    ) or 0
    refunded = db.scalar(
        select(func.coalesce(func.sum(Refund.amount_cents), 0)).where(
            Refund.created_at >= today, Refund.status != 2
        )
    ) or 0
    trend = []
    for day in days:
        start = datetime.fromisoformat(day) - timedelta(hours=8)
        end = start + timedelta(days=1)
        trend.append(
            {
                "day": day,
                "new_users": db.scalar(
                    select(func.count()).select_from(User).where(
                        User.created_at >= start, User.created_at < end
                    )
                ) or 0,
                "paid_cents": db.scalar(
                    select(func.coalesce(func.sum(Order.paid_cents), 0)).where(
                        Order.paid_at >= start, Order.paid_at < end, real
                    )
                ) or 0,
                "sent": mk["sent_by_day"].get(day, 0),
            }
        )
    return {
        "today": {
            "new_users": db.scalar(
                select(func.count()).select_from(User).where(User.created_at >= today)
            ) or 0,
            "paid_cents": int(paid),
            "refund_cents": int(refunded),
            "orders": db.scalar(
                select(func.count()).select_from(Order).where(Order.paid_at >= today, real)
            ) or 0,
            "sent": mk["sent_today"],
        },
        "users": db.scalar(select(func.count()).select_from(User)) or 0,
        "workspaces_active": db.scalar(
            select(func.count()).select_from(WorkspaceSubscription).where(
                WorkspaceSubscription.expire_at > utcnow()
            )
        ) or 0,
        "runners_online": mk["runners_online"],
        "ai_units_month": mk["ai_units_month"],
        "todo": {
            "transfers": db.scalar(
                select(func.count()).select_from(Order).where(
                    Order.status == 0,
                    Order.pay_channel.in_(billing.MANUAL_CHANNELS),
                    Order.claimed_paid_at.is_not(None),
                )
            ) or 0,
            "withdrawals": db.scalar(
                select(func.count()).select_from(Withdrawal).where(Withdrawal.status.in_([0, 1]))
            ) or 0,
            "mismatch": db.scalar(
                select(func.count()).select_from(Order).where(
                    Order.amount_mismatch.is_(True), Order.status == 0
                )
            ) or 0,
            "refunds_pending": db.scalar(
                select(func.count()).select_from(Refund).where(Refund.status == 0)
            ) or 0,
        },
        "jobs": [
            {"job": job, "ok": ok, "at": iso(at)}
            for job, ok, at in db.execute(
                select(CronLog.job, CronLog.ok, func.max(CronLog.created_at)).group_by(
                    CronLog.job, CronLog.ok
                )
            ).all()
        ],
        "trend": trend,
    }

def user_row(db: Session, u: User) -> dict:
    ws = db.scalar(select(Workspace).where(Workspace.owner_id == u.id))
    sub = subscription_of(db, ws.id) if ws else None
    p = db.get(Plan, sub.plan_id) if sub else None
    return {
        "id": u.id,
        "phone": u.phone,
        "username": u.username,
        "nickname": u.nickname,
        "role": u.role,
        "status": u.status,
        "balance_cents": u.balance_cents,
        "commission_cents": u.commission_cents,
        "agent_level": u.agent_level,
        "agent_rate_bp": u.agent_rate_bp,
        "effective_rate_bp": agent_service.rate_of(db, u),
        "parent_id": u.parent_id,
        "invite_code": u.invite_code,
        "workspace_name": ws.name if ws else None,
        "plan_name": p.name if p else None,
        "expire_at": iso(sub.expire_at) if sub else None,
        "created_at": iso(u.created_at),
        "last_login_at": iso(u.last_login_at),
        "last_login_ip": u.last_login_ip,
    }

@router.get('/users')
def users(
    q: str = "",
    role: str | None = None,
    agent: bool | None = None,
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=100),
    staff: User = Depends(require_staff),
    db: Session = Depends(get_db),
):
    stmt = select(User)
    if q:
        like = f"%{q}%"
        stmt = stmt.where(
            or_(
                User.phone.like(like),
                User.username.ilike(like),
                User.nickname.ilike(like),
                User.invite_code == q.upper(),
            )
        )
    if role:
        stmt = stmt.where(User.role == role)
    if agent is not None:
        stmt = stmt.where(User.agent_level > 0 if agent else User.agent_level == 0)
    total, rows = _page(db, stmt.order_by(User.id.desc()), page, size)
    return {'total': total, 'items': [user_row(db, u) for u in rows]}

@router.get('/workspaces')
def workspaces(q: str='', page: int=1, size: int=20, staff: User=Depends(require_staff), db: Session=Depends(get_db)):
    stmt = select(Workspace)
    if q:
        stmt = stmt.where(Workspace.name.ilike(f'%{q}%'))
    total, rows = _page(db, stmt.order_by(Workspace.id.desc()), page, min(size, 100))
    items = []
    for w in rows:
        u = db.get(User, w.owner_id)
        sub = subscription_of(db, w.id)
        p = db.get(Plan, sub.plan_id) if sub else None
        counts = hooks.admin_workspace_counts(db, [w.id])[w.id]
        items.append({
            "id": w.id,
            "name": w.name,
            "owner": {"id": u.id, "phone": u.phone, "nickname": u.nickname},
            "plan_name": p.name if p else None,
            "tier": sub.tier if sub else None,
            "expire_at": iso(sub.expire_at) if sub else None,
            "active": is_active(sub),
            **counts,
            "ai_units": sub.ai_units if sub else 0,
            "status": w.status,
            "created_at": iso(w.created_at),
        })
    return {'total': total, 'items': items}

@router.get('/workspaces/{wid}')
def workspace_detail(wid: int, staff: User=Depends(require_staff), db: Session=Depends(get_db)):
    w = db.get(Workspace, wid)
    if not w:
        raise NotFound('工作区不存在')
    return {
        **workspace_out(db, w),
        "owner": user_row(db, db.get(User, w.owner_id)),
        **hooks.admin_workspace_detail(db, w.id),
    }

class GrantIn(BaseModel):
    plan_id: int
    days: int = Field(gt=0, le=3650)

@router.post('/workspaces/{wid}/grant')
def grant(wid: int, body: GrantIn, request: Request, admin: User=Depends(require_admin), db: Session=Depends(get_db)):
    w = db.get(Workspace, wid)
    p = db.get(Plan, body.plan_id)
    if not w or not p:
        raise NotFound('工作区或套餐不存在')
    sub = apply_plan(db, w, p, body.days)
    audit(db, admin.id, 'workspace.grant', f'workspace:{wid}', body.model_dump(), client_ip(request))
    db.commit()
    return workspace_out(db, w)

class StatusIn(BaseModel):
    status: int = Field(ge=1, le=2)

@router.post('/workspaces/{wid}/status')
def status(wid: int, body: StatusIn, request: Request, admin: User=Depends(require_admin), db: Session=Depends(get_db)):
    w = db.get(Workspace, wid)
    if not w:
        raise NotFound('工作区不存在')
    w.status = body.status
    audit(db, admin.id, 'workspace.status', f'workspace:{wid}', body.model_dump(), client_ip(request))
    db.commit()
    return {'id': w.id, 'status': w.status}

@router.get('/plans')
def plans(staff: User=Depends(require_staff), db: Session=Depends(get_db)):
    return {
        "items": [
            {**plan_out(p), "enabled": p.enabled, "sort_order": p.sort_order}
            for p in db.scalars(select(Plan).order_by(Plan.sort_order))
        ]
    }

class PlanIn(BaseModel):
    code: str = Field(pattern=r"^[a-z0-9_]{2,32}$")
    name: str = Field(min_length=1, max_length=60)
    days: int = Field(ge=1, le=3650)
    price_cents: int = Field(ge=0)
    original_cents: int | None = Field(default=None, ge=0)
    badge: str | None = Field(default=None, max_length=20)
    description: str | None = Field(default=None, max_length=200)
    limit_per_user: int = Field(default=0, ge=0)
    enabled: bool = True
    sort_order: int = 0
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    tier: int = Field(default=0, ge=0)
    local_seats: int = Field(default=0, ge=0)
    cloud_seats: int = Field(default=0, ge=0)
    ai_units: int = Field(default=0, ge=0)
    features: list[str] = []

    def fields(self) -> dict:
        """把后台填写的时间统一转换为不带时区的 UTC。"""
        out = self.model_dump()
        for key in ("starts_at", "ends_at"):
            value = out[key]
            if value is not None:
                localized = value if value.tzinfo else value.replace(tzinfo=CN_TZ)
                out[key] = localized.astimezone(timezone.utc).replace(tzinfo=None)
        if out["starts_at"] and out["ends_at"] and out["ends_at"] <= out["starts_at"]:
            raise AppError("停售时间要晚于开售时间", fields={"ends_at": "要晚于开售时间"})
        return out


def _plan_audit(values: dict) -> dict:
    return {
        key: iso(value) if isinstance(value, datetime) else value
        for key, value in values.items()
    }

@router.post('/plans')
def add_plan(
    body: PlanIn,
    request: Request,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    if db.scalar(select(Plan.id).where(Plan.code == body.code)):
        raise Conflict("套餐编码已存在")
    values = body.fields()
    p = Plan(**values)
    db.add(p)
    audit(db, admin.id, "plan.create", body.code, _plan_audit(values), client_ip(request))
    db.commit()
    return plan_out(p)

@router.put('/plans/{pid}')
def edit_plan(
    pid: int,
    body: PlanIn,
    request: Request,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    p = db.get(Plan, pid)
    if not p:
        raise NotFound('套餐不存在')
    values = body.fields()
    for k, v in values.items():
        setattr(p, k, v)
    audit(db, admin.id, "plan.update", p.code, _plan_audit(values), client_ip(request))
    db.commit()
    return plan_out(p)

@router.get('/audit')
def audit_logs(page: int=1, size: int=20, staff: User=Depends(require_staff), db: Session=Depends(get_db)):
    total, rows = _page(db, select(AuditLog).order_by(AuditLog.id.desc()), page, size)
    return {
        "total": total,
        "items": [
            {
                "id": x.id,
                "actor_id": x.actor_id,
                "action": x.action,
                "target": x.target,
                "detail": (
                    json.loads(x.detail)
                    if x.detail and x.detail.startswith(("{", "["))
                    else x.detail
                ),
                "ip": x.ip,
                "created_at": iso(x.created_at),
            }
            for x in rows
        ],
    }
