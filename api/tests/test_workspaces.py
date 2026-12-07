from datetime import timedelta
import importlib, os
import pytest
from sqlalchemy import select
from api.billing import cardkey
from api.core.db import utcnow
from api.core.errors import PaymentRequired
from api.models import CardKey, Message, Plan, User, Workspace, WorkspaceSubscription
from api.worker import job_expiry
from api.workspaces.service import apply_plan, get_or_create_workspace, grant_trial, require_active, subscription_of
from .helpers import make_admin, register

def test_register_creates_workspace_trial_once(client, db):
    u = register(client, phone='13800000101')
    ws = db.scalar(select(Workspace).where(Workspace.owner_id == u['user']['id']))
    sub = subscription_of(db, ws.id)
    assert ws and sub and sub.trial_used and (sub.tier == 0)
    # 试用要够绑小红书、抖音各一个号（和前端演示一致）
    assert (sub.local_seats, sub.ai_units) == (2, 1500)
    before = sub.expire_at
    grant_trial(db, ws)
    db.flush()
    assert sub.expire_at == before

def test_same_tier_extension_and_upgrade_value(db):
    user = User(phone='13800000102', password_hash='x', nickname='甲')
    db.add(user)
    db.flush()
    ws = get_or_create_workspace(db, user)
    starter = db.scalar(select(Plan).where(Plan.code == 'starter_30'))
    pro = db.scalar(select(Plan).where(Plan.code == 'pro_30'))
    sub = apply_plan(db, ws, starter, 30)
    first = sub.expire_at
    apply_plan(db, ws, starter, 30)
    assert sub.expire_at == first + timedelta(days=30)
    sub.expire_at = utcnow() + timedelta(days=30)
    start = utcnow()
    apply_plan(db, ws, pro, 30)
    expected = 30 * 86400 + 30 * 86400 * (19900 / 30) / (49900 / 30)
    assert abs((sub.expire_at - start).total_seconds() - expected) < 2

def test_downgrade_active_rejected_but_expired_allowed(db):
    user = User(phone='13800000103', password_hash='x', nickname='乙')
    db.add(user)
    db.flush()
    ws = get_or_create_workspace(db, user)
    starter = db.scalar(select(Plan).where(Plan.code == 'starter_30'))
    pro = db.scalar(select(Plan).where(Plan.code == 'pro_30'))
    sub = apply_plan(db, ws, pro, 30)
    with pytest.raises(Exception) as e:
        apply_plan(db, ws, starter, 30)
    assert getattr(e.value, 'code', None) == 'plan_downgrade'
    sub.expire_at = utcnow() - timedelta(seconds=1)
    assert apply_plan(db, ws, starter, 30).tier == 1

def test_cardkey_plan_and_require_active(client, db):
    u = register(client, phone='13800000104')
    user = db.get(User, u['user']['id'])
    ws = get_or_create_workspace(db, user)
    sub = subscription_of(db, ws.id)
    sub.expire_at = utcnow() - timedelta(days=1)
    with pytest.raises(PaymentRequired):
        require_active(db, ws)
    p = db.scalar(select(Plan).where(Plan.code == 'starter_30'))
    db.add(CardKey(code='ABCDEFGHJKLMNPQR', kind='plan', plan_id=p.id, batch_no='B'))
    db.commit()
    r = client.post('/api/v1/cardkey/redeem', json={'code': 'ABCD-EFGH-JKLM-NPQR'}, headers=u['h'])
    assert r.status_code == 200, r.text
    db.refresh(sub)
    assert sub.tier == 1 and sub.expire_at > utcnow()

def test_workspace_shape(client):
    u = register(client, phone='13800000105')
    d = client.get('/api/v1/workspace', headers=u['h']).json()
    assert {'id', 'name', 'industry', 'settings', 'risk_acked', 'subscription', 'onboarding'} <= d.keys()
    assert d['subscription']['seats_used'] == {'local': 0, 'cloud': 0} and d['subscription']['ai_used'] == 0
    assert d['onboarding'] == {'runner': False, 'account': False, 'product': False, 'campaign': False}

def test_admin_grant(client, db):
    a = register(client, phone='13800000106')
    make_admin(db, a['user']['id'])
    u = register(client, phone='13800000107')
    ws = db.scalar(select(Workspace).where(Workspace.owner_id == u['user']['id']))
    p = db.scalar(select(Plan).where(Plan.code == 'pro_30'))
    r = client.post(f'/api/v1/admin/workspaces/{ws.id}/grant', json={'plan_id': p.id, 'days': 10}, headers=a['h'])
    assert r.status_code == 200, r.text
    assert r.json()['subscription']['tier'] == 2

def test_worker_fast(monkeypatch):
    monkeypatch.setenv('WORKER_FAST', '1')
    import api.worker as worker
    importlib.reload(worker)
    assert all((every <= 3 for every, _ in worker.JOBS.values()))
    monkeypatch.delenv('WORKER_FAST')
    importlib.reload(worker)

def test_expiry_reminder_once(db):
    user = User(phone='13800000108', password_hash='x', nickname='丙')
    db.add(user)
    db.flush()
    ws = get_or_create_workspace(db, user)
    p = db.scalar(select(Plan).where(Plan.code == 'starter_30'))
    sub = apply_plan(db, ws, p, 30)
    sub.expire_at = utcnow() + timedelta(hours=12)
    db.commit()
    assert job_expiry(db) == 1
    assert job_expiry(db) == 0
    assert len(db.scalars(select(Message).where(Message.user_id == user.id)).all()) == 1

def test_plan_order_fulfil(client, db):
    u = register(client, phone='13800000109')
    p = db.scalar(select(Plan).where(Plan.code == 'starter_30'))
    r = client.post('/api/v1/orders', json={'kind': 'plan', 'plan_id': p.id}, headers=u['h'])
    assert r.status_code == 200
    from api.billing.service import mark_paid
    o_no = r.json()['order_no']
    mark_paid(db, o_no, p.price_cents, channel='mock')
    db.commit()
    ws = db.scalar(select(Workspace).where(Workspace.owner_id == u['user']['id']))
    assert subscription_of(db, ws.id).tier == 1


def test_trial_upgrade_does_not_carry_free_time(db):
    user = User(phone="13800000110", password_hash="x")
    db.add(user)
    db.flush()
    workspace = get_or_create_workspace(db, user)
    trial = db.scalar(select(Plan).where(Plan.code == "trial"))
    starter = db.scalar(select(Plan).where(Plan.code == "starter_30"))
    apply_plan(db, workspace, trial, 20)
    started = utcnow()
    sub = apply_plan(db, workspace, starter, 30)
    assert abs((sub.expire_at - started).total_seconds() - 30 * 86400) < 2


def test_plan_refund_reduces_subscription_time(client, db):
    admin = register(client, phone="13800000111")
    make_admin(db, admin["user"]["id"])
    user = register(client, phone="13800000112")
    plan = db.scalar(select(Plan).where(Plan.code == "starter_30"))
    response = client.post(
        "/api/v1/orders",
        json={"kind": "plan", "plan_id": plan.id},
        headers=user["h"],
    )
    from api.billing.service import mark_paid
    from api.models import Order

    order = db.scalar(select(Order).where(Order.order_no == response.json()["order_no"]))
    mark_paid(db, order.order_no, order.amount_cents, channel="mock")
    db.commit()
    workspace = db.scalar(select(Workspace).where(Workspace.owner_id == user["user"]["id"]))
    sub = subscription_of(db, workspace.id)
    before = sub.expire_at
    refund = client.post(
        f"/api/v1/admin/orders/{order.order_no}/refund",
        json={"amount_cents": order.amount_cents // 2, "reason": "测试退款", "to_balance": True},
        headers=admin["h"],
    )
    assert refund.status_code == 200, refund.text
    db.refresh(sub)
    assert abs((before - sub.expire_at).total_seconds() - 15 * 86400) < 2


def test_llm_is_private_setting(client, db):
    admin = register(client, phone="13800000113")
    make_admin(db, admin["user"]["id"])
    settings = client.get("/api/v1/admin/settings", headers=admin["h"]).json()
    assert "llm" not in settings
    assert "llm" not in client.get("/api/v1/site").json()
    response = client.put(
        "/api/v1/admin/settings/llm",
        json={"enabled": False},
        headers=admin["h"],
    )
    assert response.status_code == 404


def test_dashboard_contract(client, db):
    admin = register(client, phone="13800000114")
    make_admin(db, admin["user"]["id"])
    data = client.get("/api/v1/admin/dashboard", headers=admin["h"]).json()
    assert set(data) == {
        "today",
        "users",
        "workspaces_active",
        "runners_online",
        "ai_units_month",
        "todo",
        "jobs",
        "trend",
    }
    assert {"new_users", "paid_cents", "refund_cents", "orders", "sent"} <= data["today"].keys()
    assert len(data["trend"]) == 14


def test_workspace_uses_marketing_hook(client, monkeypatch):
    user = register(client, phone="13800000115")

    def fake_usage(_db, _workspace_id):
        return {
            "ai_used": 123,
            "seats_used": {"local": 2, "cloud": 1},
            "onboarding": {"runner": True, "account": True, "product": False, "campaign": False},
        }

    monkeypatch.setattr("api.mk.hooks.workspace_usage", fake_usage)
    data = client.get("/api/v1/workspace", headers=user["h"]).json()
    assert data["subscription"]["ai_used"] == 123
    assert data["subscription"]["seats_used"] == {"local": 2, "cloud": 1}
    assert data["onboarding"]["runner"] is True
