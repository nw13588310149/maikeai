from __future__ import annotations

import uuid
from datetime import timedelta

from sqlalchemy import select

from api.billing import service as billing
from api.core import site
from api.core.db import utcnow
from api.models import Commission, Merchant, Order, Plan, User, Workspace, WorkspaceSubscription

from .helpers import make_admin, register


def ensure_plan(db, code: str, *, days: int = 30, price_cents: int = 3000) -> Plan:
    plan = db.scalar(select(Plan).where(Plan.code == code))
    if plan is None:
        plan = Plan(
            code=code,
            name=code,
            days=days,
            price_cents=price_cents,
            tier=1,
            enabled=True,
        )
        db.add(plan)
        db.commit()
    return plan


def paid_order(client, db, h, channel="alipay", code="test_month_30") -> Order:
    """模拟一笔真实渠道付款（直接走统一入账函数）。"""
    pid = ensure_plan(db, code).id
    no = client.post("/api/v1/orders", json={"kind": "plan", "plan_id": pid}, headers=h).json()["order_no"]
    o = db.scalar(select(Order).where(Order.order_no == no))
    billing.mark_paid(db, no, o.amount_cents, channel=channel, trade_no="T" + no)
    db.commit()
    billing.after_paid(o.id)
    db.refresh(o)
    return o


def chain(client, db):
    """a(1级) → b(2级) → c(普通用户)"""
    a = register(client)
    ua = db.get(User, a["user"]["id"])
    ua.agent_level = 1
    db.commit()
    b = register(client, invite=a["user"]["invite_code"])
    assert client.post("/api/v1/agent/apply", headers=b["h"]).json()["level"] == 2
    c = register(client, invite=b["user"]["invite_code"])
    return a, b, c


def _settle_now(db, rows):
    for r in rows:
        r.settle_at = utcnow() - timedelta(seconds=1)
    db.commit()
    from api.worker import job_settle
    job_settle(db)


def test_nearest_commission_settles_into_balance(client, db):
    a, b, c = chain(client, db)
    o = paid_order(client, db, c["h"])
    rows = db.scalars(select(Commission).where(Commission.order_id == o.id)).all()
    assert [(r.agent_id, r.amount_cents) for r in rows] == [(b["user"]["id"], 3000 * 2000 // 10000)]
    # 余额 / 卡密 / 模拟支付不计佣
    paid_order(client, db, c["h"], channel="balance")
    assert len(db.scalars(select(Commission)).all()) == 1
    s = client.get("/api/v1/agent", headers=b["h"]).json()
    assert s["pending_cents"] == 600 and s["settled_cents"] == 0 and s["balance_cents"] == 0
    # 到期自动转入余额，记一条佣金流水；重复跑不重复入账
    _settle_now(db, rows)
    _settle_now(db, rows)
    s = client.get("/api/v1/agent", headers=b["h"]).json()
    assert s["settled_cents"] == 600 and s["pending_cents"] == 0 and s["balance_cents"] == 600 and s["debt_cents"] == 0
    w = client.get("/api/v1/wallet", headers=b["h"]).json()
    assert w["balance_cents"] == 600 and [i["kind"] for i in w["items"]] == ["commission"]
    # 不能提现，也没有“转入余额”
    r = client.post("/api/v1/agent/withdrawals", json={"amount_cents": 600, "account": "13800000000", "real_name": "张三"},
                    headers=b["h"])
    assert r.status_code == 400 and "自动转入余额" in r.json()["error"]["message"]
    assert client.post("/api/v1/agent/to-balance", json={"amount_cents": 100}, headers=b["h"]).status_code == 400
    # 余额可以直接买托管
    site.put(db, "billing", {**site.get(db, "billing"), "balance_pay_enabled": True})
    db.commit()
    pid = ensure_plan(db, "test_trial_7", days=7, price_cents=600).id
    no = client.post("/api/v1/orders", json={"kind": "plan", "plan_id": pid}, headers=b["h"]).json()["order_no"]
    r = client.post(f"/api/v1/orders/{no}/pay", json={"pay_type": "balance"}, headers=b["h"])
    assert r.status_code == 200, r.text
    assert client.get("/api/v1/wallet", headers=b["h"]).json()["balance_cents"] == 0


def test_settled_commission_refund_takes_balance_then_debt(client, db):
    a, b, c = chain(client, db)
    admin = register(client)
    make_admin(db, admin["user"]["id"])
    o = paid_order(client, db, c["h"])
    _settle_now(db, db.scalars(select(Commission).where(Commission.order_id == o.id)).all())
    ub = db.get(User, b["user"]["id"])
    billing.wallet_change(db, ub.id, -400, "purchase", remark="花掉一部分")
    db.commit()
    # 全额退款：余额里剩的 200 扣掉，另外 400 记欠款
    r = client.post(f"/api/v1/admin/orders/{o.order_no}/refund", json={"amount_cents": 3000, "reason": "全退", "to_balance": True},
                    headers=admin["h"])
    assert r.status_code == 200, r.text
    s = client.get("/api/v1/agent", headers=b["h"]).json()
    assert s["balance_cents"] == 0 and s["debt_cents"] == 400
    # 下一笔佣金先抵扣欠款，剩下的进余额
    o2 = paid_order(client, db, c["h"])
    _settle_now(db, db.scalars(select(Commission).where(Commission.order_id == o2.id)).all())
    s = client.get("/api/v1/agent", headers=b["h"]).json()
    assert s["debt_cents"] == 0 and s["balance_cents"] == 200


def test_legacy_withdrawal_reject_goes_to_balance(client, db):
    from api.models import Withdrawal
    a, b, c = chain(client, db)
    admin = register(client)
    make_admin(db, admin["user"]["id"])
    w = Withdrawal(user_id=b["user"]["id"], amount_cents=500, method="alipay", account="13800000000", real_name="张三")
    db.add(w)
    db.commit()
    assert client.get("/api/v1/agent", headers=b["h"]).json()["has_withdrawals"] is True
    r = client.post(f"/api/v1/admin/withdrawals/{w.id}", json={"action": "reject", "remark": "停用提现"}, headers=admin["h"])
    assert r.json()["status"] == 2
    assert client.get("/api/v1/wallet", headers=b["h"]).json()["balance_cents"] == 500


def test_diff_mode_and_rate_constraints(client, db):
    site.put(db, "agent", {**site.get(db, "agent"), "mode": "diff"})
    db.commit()
    a, b, c = chain(client, db)
    o = paid_order(client, db, c["h"])
    got = {r.agent_id: r.amount_cents for r in db.scalars(select(Commission).where(Commission.order_id == o.id))}
    assert got == {b["user"]["id"]: 600, a["user"]["id"]: 300}
    # 上级给下级调比例：不能高于等于自己
    r = client.patch(f"/api/v1/agent/downlines/{b['user']['id']}/rate", json={"rate_bp": 3000}, headers=a["h"])
    assert r.status_code == 400
    r = client.patch(f"/api/v1/agent/downlines/{b['user']['id']}/rate", json={"rate_bp": 2500}, headers=a["h"])
    assert r.json()["rate_bp"] == 2500
    # 不是自己的直属下级
    r = client.patch(f"/api/v1/agent/downlines/{c['user']['id']}/rate", json={"rate_bp": 100}, headers=a["h"])
    assert r.status_code == 404


def test_refund_reverses_commission_and_time(client, db):
    a, b, c = chain(client, db)
    admin = register(client)
    make_admin(db, admin["user"]["id"])
    o = paid_order(client, db, c["h"])
    d = client.get(f"/api/v1/admin/orders/{o.order_no}", headers=admin["h"]).json()
    assert d["refundable_cents"] == 3000 and 0 < d["suggested_refund_cents"] <= 3000
    r = client.post(f"/api/v1/admin/orders/{o.order_no}/refund",
                    json={"amount_cents": 1500, "reason": "用户申请", "to_balance": True}, headers=admin["h"])
    assert r.status_code == 200, r.text
    com = db.scalar(select(Commission).where(Commission.order_id == o.id))
    db.refresh(com)
    assert com.amount_cents == 300
    assert client.get("/api/v1/wallet", headers=c["h"]).json()["balance_cents"] == 1500
    workspace = db.scalar(select(Workspace).where(Workspace.owner_id == c["user"]["id"]))
    sub = db.scalar(
        select(WorkspaceSubscription).where(WorkspaceSubscription.workspace_id == workspace.id)
    )
    assert abs((sub.expire_at - utcnow()).total_seconds() - 15 * 86400) < 2
    client.post(f"/api/v1/admin/orders/{o.order_no}/refund", json={"amount_cents": 1500, "reason": "全退", "to_balance": True},
                headers=admin["h"])
    db.refresh(com)
    assert com.status == 4 and com.amount_cents == 0
    db.refresh(o)
    assert o.status == 2


def test_admin_roles_and_balance(client, db):
    u = register(client)
    r = client.get("/api/v1/admin/dashboard", headers=u["h"])
    assert r.status_code == 403
    sup = register(client)
    make_admin(db, sup["user"]["id"], "support")
    assert client.get("/api/v1/admin/dashboard", headers=sup["h"]).status_code == 200
    assert client.get("/api/v1/admin/merchants", headers=sup["h"]).status_code == 403
    admin = register(client)
    make_admin(db, admin["user"]["id"])
    rid = uuid.uuid4().hex
    body = {"delta_cents": 1000, "remark": "活动补偿", "request_id": rid}
    assert client.post(f"/api/v1/admin/users/{u['user']['id']}/balance", json=body, headers=admin["h"]).status_code == 200
    assert client.post(f"/api/v1/admin/users/{u['user']['id']}/balance", json=body, headers=admin["h"]).status_code == 409
    assert client.get("/api/v1/wallet", headers=u["h"]).json()["balance_cents"] == 1000
    # 封禁后会话失效
    client.patch(f"/api/v1/admin/users/{u['user']['id']}", json={"status": 2}, headers=admin["h"])
    assert client.get("/api/v1/me", headers=u["h"]).status_code == 401
    logs = client.get("/api/v1/admin/audit", headers=admin["h"]).json()["items"]
    assert {"user.balance", "user.update"} <= {x["action"] for x in logs}


def test_merchant_secrets_never_returned(client, db):
    from .test_payments import ALI_CFG
    admin = register(client)
    make_admin(db, admin["user"]["id"])
    body = {"channel": "alipay", "name": "主商户", "enabled": True, "priority": 5, "methods": ["f2f", "wap"], "config": ALI_CFG}
    r = client.post("/api/v1/admin/merchants", json=body, headers=admin["h"])
    assert r.status_code == 200, r.text
    m = r.json()
    assert m["config"]["app_private_key"] == "已设置" and "PRIVATE" not in r.text
    assert m["notify_url"].endswith(f"/api/v1/pay/notify/alipay/{m['id']}")
    # 更新时密钥留空 = 不改
    body["config"] = {**ALI_CFG, "app_private_key": "", "alipay_public_key": m["config"]["alipay_public_key"]}
    body["priority"] = 7
    r = client.put(f"/api/v1/admin/merchants/{m['id']}", json=body, headers=admin["h"])
    assert r.status_code == 200, r.text
    from api.payments.service import merchant_config
    cfg = merchant_config(db.get(Merchant, m["id"]))
    assert cfg["app_private_key"] == ALI_CFG["app_private_key"].strip()
    assert cfg["alipay_public_key"] == ALI_CFG["alipay_public_key"].strip()
    # 坏密钥不能启用
    bad = {**body, "config": {**ALI_CFG, "app_private_key": "not-a-key"}}
    assert client.put(f"/api/v1/admin/merchants/{m['id']}", json=bad, headers=admin["h"]).status_code == 400
    meta = client.get("/api/v1/admin/merchants", headers=admin["h"]).json()
    assert {c["code"] for c in meta["channels"]} == {"alipay", "alipayVibe", "wechat", "wechatAppPay", "shengpay", "lakalapay"}


def test_bank_confirm_and_report(client, db):
    site.put(db, "bank", {**site.get(db, "bank"), "enabled": True})
    db.commit()
    sup = register(client)
    make_admin(db, sup["user"]["id"], "support")
    admin = register(client)
    make_admin(db, admin["user"]["id"])
    u = register(client)
    plan = ensure_plan(db, "test_bank_30")
    pid = plan.id
    no = client.post("/api/v1/orders", json={"kind": "plan", "plan_id": pid}, headers=u["h"]).json()["order_no"]
    client.post(f"/api/v1/orders/{no}/pay", json={"pay_type": "bank"}, headers=u["h"])
    client.post(f"/api/v1/orders/{no}/claim-transfer", headers=u["h"])
    todo = client.get("/api/v1/admin/orders?claimed=true", headers=sup["h"]).json()
    assert todo["total"] == 1
    r = client.post(f"/api/v1/admin/orders/{no}/confirm-paid", json={"amount_cents": 100}, headers=sup["h"])
    assert r.status_code == 400
    r = client.post(f"/api/v1/admin/orders/{no}/confirm-paid", json={"amount_cents": 3000}, headers=sup["h"])
    assert r.json()["status"] == 1
    rep = client.get("/api/v1/admin/reports/daily?days=2", headers=admin["h"]).json()["items"]
    assert rep[0]["channel"] == "bank" and rep[0]["paid_cents"] == 3000
    csv = client.get("/api/v1/admin/reports/orders.csv?date_from=2020-01-01&date_to=2099-01-01", headers=admin["h"])
    assert no in csv.text
    # 赠送天数
    workspace = db.scalar(select(Workspace).where(Workspace.owner_id == u["user"]["id"]))
    r = client.post(
        f"/api/v1/admin/workspaces/{workspace.id}/grant",
        json={"plan_id": plan.id, "days": 3},
        headers=admin["h"],
    )
    assert r.status_code == 200, r.text
    sub = db.scalar(
        select(WorkspaceSubscription).where(WorkspaceSubscription.workspace_id == workspace.id)
    )
    assert abs((sub.expire_at - utcnow()).total_seconds() - 33 * 86400) < 2


def test_settings_validation(client, db):
    admin = register(client)
    make_admin(db, admin["user"]["id"])
    r = client.put("/api/v1/admin/settings/billing", json={"order_timeout_minutes": "x"}, headers=admin["h"])
    assert r.status_code == 400
    r = client.put("/api/v1/admin/settings/contact", json={"wechat": "kefu01", "evil": 1}, headers=admin["h"])
    assert r.json()["wechat"] == "kefu01" and "evil" not in r.json()
    assert client.get("/api/v1/site").json()["contact"]["wechat"] == "kefu01"
    r = client.put("/api/v1/admin/settings/contact", json={"shop_url": "javascript:alert(1)"}, headers=admin["h"])
    assert r.status_code == 400
    r = client.put("/api/v1/admin/settings/contact", json={"shop_url": "https://wzyp.cn/shop/x"}, headers=admin["h"])
    assert client.get("/api/v1/site").json()["contact"]["shop_url"] == "https://wzyp.cn/shop/x"
