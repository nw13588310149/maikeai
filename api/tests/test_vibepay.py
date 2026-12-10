"""支付宝 vibe pay 次数包：下单拿购买链接、查单时比对剩余次数再核销、核销只做一次、到账开通套餐。

支付宝网关用 MockTransport 模拟，请求和返回都按 RSA2 签名验签，和官方支付宝通道的测试一样。
"""
from __future__ import annotations

import json
import urllib.parse

import httpx
from sqlalchemy import select

from api.models import Workspace, WorkspaceSubscription
from api.payments import alipay as alipay_mod
from api.payments import rsa
from api.payments.alipay_vibe import DEFAULT_PRODUCT_ID

from .helpers import register
from .test_payments import ALI_CFG, IOS_UA, PC_UA, WX_UA, _mch_pub, _plat_pri, add_merchant, new_order, patch_http


class FakeVibe:
    """模拟支付宝那边：一个商品两档，买家的剩余次数，按 outBizNo 记下的核销。"""

    def __init__(self):
        self.left: dict[str, int] = {}
        self.verified: dict[str, int] = {}
        self.calls: list[str] = []

    def handler(self, req: httpx.Request) -> httpx.Response:
        params = dict(urllib.parse.parse_qsl(req.content.decode()))
        assert rsa.verify(_mch_pub, rsa.sorted_query(params), params["sign"])
        method = params["method"]
        assert method.startswith("alipay.aipay.nowpaydirect.")
        biz = json.loads(params["biz_content"])
        assert biz["outProductId"] == DEFAULT_PRODUCT_ID
        name = method.removeprefix("alipay.aipay.nowpaydirect.")
        self.calls.append(name)
        buyer = str(biz.get("externalBuyerId") or "")
        ok = {"code": "10000", "msg": "Success"}
        if name == "charge.query":
            node = {**ok, "chargeList": [{"chargeId": "C199", "chargeName": "入门版", "price": "199.00", "quota": 1},
                                         {"chargeId": "C499", "chargeName": "专业版", "price": "499.00", "quota": 1}]}
        elif name == "purchase.create":
            node = {**ok, "purchaseUrl": f"https://render.alipay.com/p/buy?c={biz['chargeId']}&b={buyer}"}
        elif name == "quota.query":
            node = {**ok, "remainQuota": self.left.get(buyer, 0)}
        elif name == "quota.verify":
            biz_no = biz["outBizNo"]
            if biz_no not in self.verified:
                assert self.left.get(buyer, 0) >= biz["quota"]
                self.left[buyer] -= biz["quota"]
                self.verified[biz_no] = biz["quota"]
            node = {**ok, "verifyId": f"V{biz_no}"}
        elif name == "quota.refresh":
            biz_no = biz["outBizNo"]
            if biz_no in self.verified:
                node = {**ok, "verifyId": f"V{biz_no}", "status": "SUCCESS"}
            else:
                node = {"code": "40004", "msg": "Business Failed", "sub_code": "VERIFY_NOT_EXIST", "sub_msg": "核销记录不存在"}
        else:
            raise AssertionError(method)
        text = json.dumps(node, ensure_ascii=False, separators=(",", ":"))
        key = method.replace(".", "_") + "_response"
        return httpx.Response(200, text='{"' + key + '":' + text + ',"sign":"' + rsa.sign(_plat_pri, text) + '"}')


def setup(client, db, monkeypatch):
    fake = FakeVibe()
    patch_http(monkeypatch, alipay_mod, fake.handler)
    add_merchant(db, "alipayVibe", ALI_CFG)
    u = register(client)
    return fake, u, new_order(client, db, u["h"])


def pay(client, u, order, ua=PC_UA) -> dict:
    return client.post(f"/api/v1/orders/{order.order_no}/pay", json={"pay_type": "alipay"}, headers={**u["h"], "user-agent": ua}).json()


def check(client, u, order):
    client.post(f"/api/v1/orders/{order.order_no}/check", headers=u["h"])


def test_vibe_purchase_verify_and_fulfil(client, db, monkeypatch):
    fake, u, o = setup(client, db, monkeypatch)
    buyer = str(u["user"]["id"])
    fake.left[buyer] = 2  # 以前买过、还没用掉的次数：不能算成这一单

    act = pay(client, u, o)["action"]
    # 按订单金额 199 元找到 C199 这一档，链接给的是这个买家
    assert act["type"] == "qrcode" and act["method"] == "alipay_vibe"
    assert act["code"] == f"https://render.alipay.com/p/buy?c=C199&b={buyer}"
    assert act["info"]["vibe"] == {"charge_id": "C199", "count": 1, "baseline": 2}

    # 还没买：剩余次数没变，不核销、不入账
    check(client, u, o)
    db.refresh(o)
    assert o.status == 0 and "quota.verify" not in fake.calls

    # 买了一次：多出 1 次，核销 1 次，订单入账、套餐开通
    fake.left[buyer] += 1
    check(client, u, o)
    db.refresh(o)
    assert o.status == 1 and o.pay_channel == "alipayVibe" and o.channel_trade_no == f"V{o.order_no}"
    assert fake.verified == {o.order_no: 1} and fake.left[buyer] == 2
    ws = db.scalar(select(Workspace).where(Workspace.owner_id == u["user"]["id"]))
    sub = db.scalar(select(WorkspaceSubscription).where(WorkspaceSubscription.workspace_id == ws.id))
    assert sub is not None and abs((sub.expire_at - o.paid_at).total_seconds() - 30 * 86400) < 1

    # 再查几次：不会再核销
    for _ in range(2):
        check(client, u, o)
    assert fake.calls.count("quota.verify") == 1 and fake.left[buyer] == 2


def test_vibe_recovers_after_verify(client, db, monkeypatch):
    """核销做完了但入账前断了：下次查单先查核销结果，直接入账，不再扣次数。"""
    fake, u, o = setup(client, db, monkeypatch)
    buyer = str(u["user"]["id"])
    pay(client, u, o)
    fake.verified[o.order_no] = 1
    check(client, u, o)
    db.refresh(o)
    assert o.status == 1 and "quota.verify" not in fake.calls and fake.left.get(buyer, 0) == 0


def test_alipay_only_cashier(client, db, monkeypatch):
    """后台「收银台只用支付宝」（站点默认开着）：只列支付宝，微信、转账、余额都不能发起。"""
    from api.core import site
    site.put(db, "billing", {**site.get(db, "billing"), "alipay_only": True, "balance_pay_enabled": True})
    site.put(db, "bank", {**site.get(db, "bank"), "enabled": True})
    db.commit()
    fake, u, o = setup(client, db, monkeypatch)
    opts = client.get(f"/api/v1/orders/{o.order_no}/pay-options", headers={**u["h"], "user-agent": PC_UA}).json()["options"]
    assert [x["type"] for x in opts] == ["alipay"] and opts[0]["available"]
    for pay_type in ("wechat", "bank", "balance"):
        r = client.post(f"/api/v1/orders/{o.order_no}/pay", json={"pay_type": pay_type}, headers={**u["h"], "user-agent": PC_UA})
        assert r.status_code == 400 and "只支持支付宝" in r.text, r.text
    assert pay(client, u, o)["action"]["method"] == "alipay_vibe"


def test_vibe_tier_map_and_scenes(client, db, monkeypatch):
    fake = FakeVibe()
    patch_http(monkeypatch, alipay_mod, fake.handler)
    add_merchant(db, "alipayVibe", {**ALI_CFG, "tier_map": json.dumps({"starter_30": {"charge_id": "C499", "count": 3}})})
    u = register(client)
    o = new_order(client, db, u["h"])
    # 后台指定了档位：不按金额找，次数用后台写的
    act = pay(client, u, o, IOS_UA)["action"]
    assert act["type"] == "qrcode" and "c=C499" in act["code"] and act["info"]["vibe"]["count"] == 3
    assert "charge.query" not in fake.calls
    # 微信里打不开支付宝链接：不走次数包
    act = pay(client, u, o, WX_UA)["action"]
    assert act["type"] == "guide"
