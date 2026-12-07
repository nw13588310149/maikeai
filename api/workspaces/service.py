from __future__ import annotations
from datetime import timedelta
from sqlalchemy import select
from sqlalchemy.orm import Session
from ..core import site
from ..core.db import utcnow
from ..core.errors import AppError, PaymentRequired
from ..models import Plan, User, Workspace, WorkspaceSubscription
DEFAULT_SETTINGS = {'active_start': '09:00', 'active_end': '22:30', 'default_mode': 'review'}

def get_or_create_workspace(db: Session, user: User) -> Workspace:
    ws = db.scalar(select(Workspace).where(Workspace.owner_id == user.id))
    if ws:
        return ws
    label = (user.nickname or '').strip() or (user.phone[-4:] if user.phone else user.username or str(user.id))
    ws = Workspace(owner_id=user.id, name=f'{label}的工作区', settings=dict(DEFAULT_SETTINGS))
    db.add(ws)
    db.flush()
    return ws

def subscription_of(db: Session, workspace_id: int):
    return db.scalar(select(WorkspaceSubscription).where(WorkspaceSubscription.workspace_id == workspace_id))

def is_active(sub):
    return bool(sub and sub.expire_at > utcnow())

def require_active(db: Session, workspace: Workspace):
    sub = subscription_of(db, workspace.id)
    if not is_active(sub):
        raise PaymentRequired('当前工作区没有有效订阅')
    return sub

def _snapshot(sub, plan):
    sub.plan_id = plan.id
    sub.tier = plan.tier
    sub.local_seats = plan.local_seats
    sub.cloud_seats = plan.cloud_seats
    sub.ai_units = plan.ai_units
    sub.remind_stage = 0

def apply_plan(db: Session, workspace: Workspace, plan: Plan, days: int):
    if days <= 0:
        raise AppError('套餐天数必须大于 0')
    now = utcnow()
    sub = subscription_of(db, workspace.id)
    if sub and sub.expire_at > now and (plan.tier < sub.tier):
        raise AppError('当前套餐到期后才能购买更低档的套餐', code='plan_downgrade')
    if sub is None:
        sub = WorkspaceSubscription(
            workspace_id=workspace.id,
            plan_id=plan.id,
            tier=plan.tier,
            local_seats=plan.local_seats,
            cloud_seats=plan.cloud_seats,
            ai_units=plan.ai_units,
            expire_at=now + timedelta(days=days),
        )
        db.add(sub)
    elif sub.expire_at <= now:
        _snapshot(sub, plan)
        sub.expire_at = now + timedelta(days=days)
    elif plan.tier == sub.tier:
        _snapshot(sub, plan)
        sub.expire_at = sub.expire_at + timedelta(days=days)
    else:
        old = db.get(Plan, sub.plan_id)
        remain = max(0, (sub.expire_at - now).total_seconds())
        carry = 0.0
        if old and old.price_cents > 0 and (old.days > 0) and (plan.price_cents > 0) and (plan.days > 0):
            carry = remain * (old.price_cents / (old.days * 86400)) / (plan.price_cents / (plan.days * 86400))
        _snapshot(sub, plan)
        sub.expire_at = now + timedelta(days=days, seconds=carry)
    db.flush()
    return sub

def grant_trial(db: Session, workspace: Workspace):
    days = int(site.get(db, 'register').get('trial_days', 0))
    sub = subscription_of(db, workspace.id)
    if days <= 0 or (sub and sub.trial_used):
        return sub
    plan = db.scalar(select(Plan).where(Plan.code == 'trial'))
    if not plan:
        return sub
    sub = apply_plan(db, workspace, plan, days)
    sub.trial_used = True
    db.flush()
    return sub
