"""邀请码注册双方顺延工作区订阅；真实支付佣金逻辑不变。"""
from __future__ import annotations

from datetime import timedelta

from sqlalchemy import select

from api.billing import service as billing
from api.core import site
from api.core.db import utcnow
from api.models import Commission, Order, User, Workspace, WorkspaceSubscription

from .helpers import register
from .test_agent_admin import paid_order


def _sub(db, user_id: int) -> WorkspaceSubscription:
    workspace = db.scalar(select(Workspace).where(Workspace.owner_id == user_id))
    return db.scalar(
        select(WorkspaceSubscription).where(WorkspaceSubscription.workspace_id == workspace.id)
    )


def _enable_gift(db, days: int = 1) -> None:
    site.put(db, "register", {**site.get(db, "register"), "invite_gift_days": days})
    db.commit()


def test_invite_register_gifts_both_one_day(client, db):
    _enable_gift(db)
    a = register(client)
    b = register(client, invite=a["user"]["invite_code"])
    assert db.get(User, b["user"]["id"]).parent_id == a["user"]["id"]
    for user in (a, b):
        remaining = (_sub(db, user["user"]["id"]).expire_at - utcnow()).total_seconds()
        assert 7.9 * 86400 < remaining <= 8 * 86400
    orders = db.scalars(select(Order).where(Order.pay_channel == billing.INVITE_CHANNEL)).all()
    assert len(orders) == 2 and all(o.amount_cents == 0 and o.status == billing.PAID for o in orders)
    assert {o.user_id for o in orders} == {a["user"]["id"], b["user"]["id"]}
    titles = {m["title"] for m in client.get("/api/v1/messages", headers=a["h"]).json()["items"]}
    assert "邀请奖励到账" in titles
    assert client.get("/api/v1/agent", headers=a["h"]).json()["invite_gift_days"] == 1


def test_no_invite_code_no_gift(client, db):
    _enable_gift(db)
    u = register(client)
    remaining = (_sub(db, u["user"]["id"]).expire_at - utcnow()).total_seconds()
    assert 6.9 * 86400 < remaining <= 7 * 86400
    assert db.scalar(select(Order).where(Order.pay_channel == billing.INVITE_CHANNEL)) is None


def test_invite_gift_days_zero_disables(client, db):
    site.put(db, "register", {**site.get(db, "register"), "invite_gift_days": 0})
    db.commit()
    a = register(client)
    b = register(client, invite=a["user"]["invite_code"])
    assert db.get(User, b["user"]["id"]).parent_id == a["user"]["id"]
    assert all(
        6.9 * 86400 < (_sub(db, row["user"]["id"]).expire_at - utcnow()).total_seconds() <= 7 * 86400
        for row in (a, b)
    )
    assert db.scalar(select(Order).where(Order.pay_channel == billing.INVITE_CHANNEL)) is None


def test_invite_gift_extends_active_subscription(client, db):
    _enable_gift(db)
    a = register(client)
    sub = _sub(db, a["user"]["id"])
    before = sub.expire_at
    register(client, invite=a["user"]["invite_code"])
    db.refresh(sub)
    assert sub.expire_at == before + timedelta(days=1)
    register(client, invite=a["user"]["invite_code"])
    db.refresh(sub)
    assert sub.expire_at == before + timedelta(days=2)


def test_invite_gift_revives_expired_subscription(client, db):
    _enable_gift(db)
    a = register(client)
    sub = _sub(db, a["user"]["id"])
    sub.expire_at = utcnow() - timedelta(hours=1)
    db.commit()
    register(client, invite=a["user"]["invite_code"])
    db.refresh(sub)
    assert sub.expire_at > utcnow()
    assert 0.9 * 86400 < (sub.expire_at - utcnow()).total_seconds() <= 86400


def test_invite_gift_no_commission_paid_order_still_commissions(client, db):
    _enable_gift(db)
    a = register(client)
    ua = db.get(User, a["user"]["id"])
    ua.agent_level = 1
    db.commit()
    b = register(client, invite=a["user"]["invite_code"])
    assert db.scalars(select(Commission)).all() == []
    o = paid_order(client, db, b["h"])
    rows = db.scalars(select(Commission).where(Commission.order_id == o.id)).all()
    assert len(rows) == 1 and rows[0].agent_id == a["user"]["id"] and rows[0].amount_cents > 0
