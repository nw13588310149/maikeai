"""个人收款码：扫码付款 → 用户点“我已支付” → 客服核对入账；体验卡限购在套餐列表里标出来；日卡。"""
from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import select

from api.core import site
from api.core.db import utcnow
from api.models import Order, Plan, RechargePackage, WalletLedger, Workspace, WorkspaceSubscription

from .helpers import make_admin, register

WX = "wxp://f2f0test"
ALI = "https://qr.alipay.com/test"


def plan_id(db, code: str) -> int:
    return db.scalar(select(Plan.id).where(Plan.code == code))


def ensure_special_plans(db) -> None:
    plans = [
        dict(
            code="test_day_1",
            name="日卡",
            days=1,
            price_cents=150,
            tier=1,
            sort_order=-2,
        ),
        dict(
            code="test_trial_7",
            name="7 天体验",
            days=7,
            price_cents=600,
            tier=1,
            badge="新人",
            limit_per_user=1,
            sort_order=-1,
        ),
        dict(
            code="test_promo_30_37",
            name="限时特惠",
            days=37,
            price_cents=3000,
            original_cents=3700,
            tier=1,
            starts_at=datetime(2026, 11, 25, 16),
            ends_at=datetime(2026, 12, 10, 16),
            sort_order=0,
        ),
    ]
    for values in plans:
        if not db.scalar(select(Plan.id).where(Plan.code == values["code"])):
            db.add(Plan(**values))
    db.commit()


def enable_qr(db, **kw) -> None:
    site.put(db, "qrpay", {**site.get(db, "qrpay"), "enabled": True, "wechat": WX, "alipay": ALI, **kw})
    db.commit()


def order(client, db, h, code="starter_30") -> str:
    r = client.post("/api/v1/orders", json={"kind": "plan", "plan_id": plan_id(db, code)}, headers=h)
    assert r.status_code == 200, r.text
    return r.json()["order_no"]


def test_qr_options_only_when_enabled(client, db):
    u = register(client)
    no = order(client, db, u["h"])
    opts = {o["type"]: o for o in client.get(f"/api/v1/orders/{no}/pay-options", headers=u["h"]).json()["options"]}
    assert not opts["wechat"].get("manual")
    enable_qr(db, alipay="")
    opts = {o["type"]: o for o in client.get(f"/api/v1/orders/{no}/pay-options", headers=u["h"]).json()["options"]}
    assert opts["wechat"]["available"] and opts["wechat"]["manual"]
    assert not opts["alipay"].get("manual")  # 没配支付宝收款码，照旧（测试环境是模拟支付）


def test_recharge_page_knows_pay_is_manual(client, db):
    """充值页据此提示“微信、支付宝不能及时到账”：只配了收款码时为真；没配收款码或有在线商户时为假。"""
    from api.models import Merchant

    assert client.get("/api/v1/recharge-packages").json()["manual_pay"] is False
    enable_qr(db, alipay="")
    assert client.get("/api/v1/recharge-packages").json()["manual_pay"] is True
    bank = Merchant(name="对公转账", channel="bank", config_enc="", enabled=True)
    db.add(bank)
    db.commit()
    assert client.get("/api/v1/recharge-packages").json()["manual_pay"] is True  # 银行转账不算在线通道
    online = Merchant(name="在线通道", channel="mock", config_enc="", enabled=True)
    db.add(online)
    db.commit()
    assert client.get("/api/v1/recharge-packages").json()["manual_pay"] is False
    online.enabled = False
    db.commit()
    assert client.get("/api/v1/recharge-packages").json()["manual_pay"] is True


def test_qr_claim_confirm_plan(client, db):
    enable_qr(db)
    sup = register(client)
    make_admin(db, sup["user"]["id"], "support")
    u = register(client)
    no = order(client, db, u["h"])
    act = client.post(f"/api/v1/orders/{no}/pay", json={"pay_type": "alipay"}, headers=u["h"]).json()["action"]
    assert act["type"] == "manual_qr" and act["code"] == ALI and act["method"] == "alipay"
    assert act["info"]["amount"] == "199.00" and len(act["info"]["remark_code"]) == 6 and act["info"]["note"]
    o = db.scalar(select(Order).where(Order.order_no == no))
    assert o.pay_channel == "qrpay" and o.pay_method == "alipay" and o.expire_at > utcnow() + timedelta(hours=23)
    # 刷新收银台能恢复收款码
    detail = client.get(f"/api/v1/orders/{no}", headers=u["h"]).json()
    assert detail["pay_action"]["type"] == "manual_qr" and detail["transfer_code"] == act["info"]["remark_code"]
    # 换成微信收款码，备注码不变
    act2 = client.post(f"/api/v1/orders/{no}/pay", json={"pay_type": "wechat"}, headers=u["h"]).json()["action"]
    assert act2["code"] == WX and act2["info"]["remark_code"] == act["info"]["remark_code"]

    r = client.post(f"/api/v1/orders/{no}/claim-transfer", headers=u["h"])
    assert r.json()["claimed_paid_at"]
    # 提交后不能再换方式，也不能取消
    assert client.post(f"/api/v1/orders/{no}/pay", json={"pay_type": "alipay"}, headers=u["h"]).status_code == 409
    assert client.post(f"/api/v1/orders/{no}/cancel", headers=u["h"]).status_code == 409
    # 超过订单有效期也不会被关掉，等客服处理
    o.expire_at = utcnow() - timedelta(minutes=1)
    db.commit()
    assert client.get(f"/api/v1/orders/{no}", headers=u["h"]).json()["status"] == 0

    assert client.get("/api/v1/admin/dashboard", headers=sup["h"]).json()["todo"]["transfers"] == 1
    assert client.get("/api/v1/admin/orders?claimed=true", headers=sup["h"]).json()["total"] == 1
    r = client.post(f"/api/v1/admin/orders/{no}/confirm-paid", json={"amount_cents": 19900}, headers=sup["h"])
    assert r.status_code == 200, r.text
    assert r.json()["status"] == 1 and r.json()["pay_channel"] == "qrpay"
    workspace = db.scalar(select(Workspace).where(Workspace.owner_id == u["user"]["id"]))
    sub = db.scalar(
        select(WorkspaceSubscription).where(WorkspaceSubscription.workspace_id == workspace.id)
    )
    assert sub.tier == 1 and sub.expire_at > utcnow() + timedelta(days=29)


def test_qr_recharge_credits_balance(client, db):
    enable_qr(db)
    admin = register(client)
    make_admin(db, admin["user"]["id"])
    u = register(client)
    pkg = db.scalar(select(RechargePackage).where(RechargePackage.amount_cents == 10000))
    no = client.post("/api/v1/orders", json={"kind": "recharge", "package_id": pkg.id}, headers=u["h"]).json()["order_no"]
    client.post(f"/api/v1/orders/{no}/pay", json={"pay_type": "wechat"}, headers=u["h"])
    client.post(f"/api/v1/orders/{no}/claim-transfer", headers=u["h"])
    client.post(f"/api/v1/admin/orders/{no}/confirm-paid", json={"amount_cents": 10000}, headers=admin["h"])
    assert client.get("/api/v1/wallet", headers=u["h"]).json()["balance_cents"] == 10000 + pkg.bonus_cents
    # 退款：充值单线下退，扣回余额
    r = client.post(f"/api/v1/admin/orders/{no}/refund", json={"amount_cents": 10000, "reason": "用户申请"},
                    headers=admin["h"])
    assert r.status_code == 200, r.text
    assert client.get("/api/v1/wallet", headers=u["h"]).json()["balance_cents"] == 0


def test_trial_limit_shown_in_plans(client, db):
    ensure_special_plans(db)
    enable_qr(db)
    anon = {p["code"]: p for p in client.get("/api/v1/plans").json()["items"]}
    assert "limit_reached" not in anon["test_trial_7"]
    u = register(client)
    mine = {p["code"]: p for p in client.get("/api/v1/plans", headers=u["h"]).json()["items"]}
    assert mine["test_trial_7"]["limit_reached"] is False and "limit_reached" not in mine["starter_30"]
    # 两笔体验卡订单都扫码付了：第一笔提交后，第二笔不能再提交
    a, b = order(client, db, u["h"], "test_trial_7"), order(client, db, u["h"], "test_trial_7")
    for no in (a, b):
        client.post(f"/api/v1/orders/{no}/pay", json={"pay_type": "wechat"}, headers=u["h"])
    assert client.post(f"/api/v1/orders/{a}/claim-transfer", headers=u["h"]).status_code == 200
    r = client.post(f"/api/v1/orders/{b}/claim-transfer", headers=u["h"])
    assert r.status_code == 400 and r.json()["error"]["code"] == "plan_limit"
    mine = {p["code"]: p for p in client.get("/api/v1/plans", headers=u["h"]).json()["items"]}
    assert mine["test_trial_7"]["limit_reached"] is True
    r = client.post("/api/v1/orders", json={"kind": "plan", "plan_id": plan_id(db, "test_trial_7")}, headers=u["h"])
    assert r.status_code == 400 and r.json()["error"]["code"] == "plan_limit"
    # 余额支付也拦：先下了两笔，第一笔付完第二笔不能再付
    v = register(client)
    c, d = order(client, db, v["h"], "test_trial_7"), order(client, db, v["h"], "test_trial_7")
    client.post(f"/api/v1/orders/{c}/pay", json={"pay_type": "wechat"}, headers=v["h"])
    client.post(f"/api/v1/orders/{c}/claim-transfer", headers=v["h"])
    assert client.post(f"/api/v1/orders/{d}/pay", json={"pay_type": "wechat"}, headers=v["h"]).status_code == 400


def test_trial_limit_reset_by_ops(client, db):
    """运营清零重置过的账号：限购从重置流水之后重新计数，没重置的账号不受影响。"""
    enable_qr(db)
    ensure_special_plans(db)
    u, w = register(client), register(client)
    for x in (u, w):
        no = order(client, db, x["h"], "test_trial_7")
        client.post(f"/api/v1/orders/{no}/pay", json={"pay_type": "wechat"}, headers=x["h"])
        client.post(f"/api/v1/orders/{no}/claim-transfer", headers=x["h"])
    db.add(WalletLedger(user_id=u["user"]["id"], delta_cents=0, balance_after=0, kind="admin",
                        idem_key=f"admin:reset-test:{u['user']['id']}", ref="reset-test", remark="运营统一清空余额"))
    db.commit()
    mine = {p["code"]: p for p in client.get("/api/v1/plans", headers=u["h"]).json()["items"]}
    assert mine["test_trial_7"]["limit_reached"] is False
    theirs = {p["code"]: p for p in client.get("/api/v1/plans", headers=w["h"]).json()["items"]}
    assert theirs["test_trial_7"]["limit_reached"] is True
    no = order(client, db, u["h"], "test_trial_7")
    client.post(f"/api/v1/orders/{no}/pay", json={"pay_type": "wechat"}, headers=u["h"])
    assert client.post(f"/api/v1/orders/{no}/claim-transfer", headers=u["h"]).status_code == 200
    r = client.post("/api/v1/orders", json={"kind": "plan", "plan_id": plan_id(db, "test_trial_7")}, headers=u["h"])
    assert r.status_code == 400 and r.json()["error"]["code"] == "plan_limit"


def test_day_plan(client, db):
    ensure_special_plans(db)
    items = client.get("/api/v1/plans").json()["items"]
    assert items[0]["code"] == "test_day_1" and items[0]["name"] == "日卡"
    assert items[0]["days"] == 1 and items[0]["price_cents"] == 150 and items[0]["per_day_cents"] == 150
    assert items[1]["code"] == "test_trial_7"


def test_promo_plan_only_sold_in_window(client, db):
    """限时特惠 30 元 37 天：只在 北京时间 11/26–12/10 出现、能下单；到点后列表里消失、下单被拒。"""
    ensure_special_plans(db)
    p = db.scalar(select(Plan).where(Plan.code == "test_promo_30_37"))
    assert (p.days, p.price_cents, p.starts_at.isoformat(), p.ends_at.isoformat()) == \
        (37, 3000, "2026-11-25T16:00:00", "2026-12-10T16:00:00")
    u = register(client)
    now = utcnow()
    for starts, ends, shown in ((now + timedelta(hours=1), now + timedelta(days=1), False),
                                (now - timedelta(hours=1), now + timedelta(days=1), True),
                                (now - timedelta(days=2), now - timedelta(seconds=1), False)):
        p.starts_at, p.ends_at = starts, ends
        db.commit()
        codes = [x["code"] for x in client.get("/api/v1/plans").json()["items"]]
        assert ("test_promo_30_37" in codes) is shown
        r = client.post("/api/v1/orders", json={"kind": "plan", "plan_id": p.id}, headers=u["h"])
        if shown:
            assert r.status_code == 200 and r.json()["days"] == 37 and r.json()["amount_cents"] == 3000
            item = next(x for x in client.get("/api/v1/plans").json()["items"] if x["code"] == "test_promo_30_37")
            assert item["ends_at"].endswith("Z") and item["original_cents"] == 3700
        else:
            assert r.status_code == 400 and r.json()["error"]["code"] == "plan_not_on_sale"


def test_admin_plan_window_in_beijing_time(client, db):
    admin = register(client)
    make_admin(db, admin["user"]["id"])
    body = {"code": "promo_x", "name": "活动", "days": 10, "price_cents": 900,
            "starts_at": "2026-12-01T00:00:00", "ends_at": "2026-12-02T00:00:00+08:00"}
    r = client.post("/api/v1/admin/plans", json=body, headers=admin["h"])
    assert r.status_code == 200, r.text
    assert r.json()["starts_at"] == "2026-11-30T16:00:00Z" and r.json()["ends_at"] == "2026-12-01T16:00:00Z"
    r = client.post("/api/v1/admin/plans", json={**body, "code": "promo_y", "ends_at": "2026-11-30T00:00:00"}, headers=admin["h"])
    assert r.status_code == 400


def test_qr_settings_validation(client, db):
    admin = register(client)
    make_admin(db, admin["user"]["id"])
    url = "/api/v1/admin/settings/qrpay"
    assert client.put(url, json={"enabled": True}, headers=admin["h"]).status_code == 400
    assert client.put(url, json={"wechat": "wxp://a b"}, headers=admin["h"]).status_code == 400
    r = client.put(url, json={"enabled": True, "wechat": WX}, headers=admin["h"])
    assert r.status_code == 200 and r.json()["wechat"] == WX
