"""支付宝 vibe pay（即刻收直连模式）次数包测试：
严格按官方 alipay.aipay.nowpaydirect.* 蛇形字段协议验证：
- charge.query 校验 capability_status 及 charging_options（sku_id/display_name/price）
- purchase.create 传 out_request_no/out_product_id/external_buyer_id/sku_id/callback_url，返回 purchase_qr_code 和 purchase_url
- quota.query 查 remaining，与下单 baseline 比对
- quota.verify 传 out_request_no/amount/consume_reason，SUCCEEDED 直接入账、PROCESSING 走 quota.refresh 收口
- 收银台轮询 GET /orders/{no} 自动触发查单核销
- 后台测试连接 POST /admin/merchants/{id}/test 真实调用 charge.query 并返回档位列表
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

from .helpers import make_admin, register
from .test_payments import ALI_CFG, IOS_UA, PC_UA, WX_UA, _mch_pub, _plat_pri, add_merchant, new_order, patch_http


class FakeVibe:
    """按支付宝即刻收直连模式官方协议模拟服务端。"""

    def __init__(self):
        self.capability_status = "ENABLED"
        self.left: dict[str, int] = {}
        self.verified: dict[str, str] = {}  # out_request_no -> SUCCEEDED / PROCESSING / FAILED
        self.verified_amount: dict[str, int] = {}
        self.verify_mode = "SUCCEEDED"
        self.calls: list[str] = []
        self.last_biz: dict[str, dict] = {}

    def handler(self, req: httpx.Request) -> httpx.Response:
        params = dict(urllib.parse.parse_qsl(req.content.decode()))
        assert rsa.verify(_mch_pub, rsa.sorted_query(params), params["sign"])
        method = params["method"]
        assert method.startswith("alipay.aipay.nowpaydirect.")
        biz = json.loads(params["biz_content"])
        assert biz["out_product_id"] == DEFAULT_PRODUCT_ID
        name = method.removeprefix("alipay.aipay.nowpaydirect.")
        self.calls.append(name)
        self.last_biz[name] = biz
        buyer = str(biz.get("external_buyer_id") or "")
        ok = {"code": "10000", "msg": "Success"}
        if name == "charge.query":
            node = {
                **ok,
                "capability_status": self.capability_status,
                "billing_mode": "QUANTITY",
                "quota_unit": "COUNT",
                "charging_options": [
                    {"sku_id": "S199", "display_name": "入门版", "price": "199.00"},
                    {"sku_id": "S499", "display_name": "专业版", "price": "499.00"},
                ],
            }
        elif name == "purchase.create":
            assert biz["out_request_no"].startswith("buy_")
            assert buyer
            sku = biz.get("sku_id", "")
            node = {
                **ok,
                "purchase_url": f"alipays://platformapi/startapp?appId=2021006180624128&sku={sku}&b={buyer}",
                "purchase_qr_code": f"https://mobilecodec.alipay.com/show.htm?sku={sku}&b={buyer}",
                "expire_time": "2026-12-10 12:30:00",
            }
        elif name == "quota.query":
            assert buyer
            rem = self.left.get(buyer, 0)
            node = {**ok, "quota_unit": "COUNT", "total": rem, "used": 0, "remaining": rem}
        elif name == "quota.verify":
            req_no = biz["out_request_no"]
            amount = int(biz["amount"])
            assert buyer and amount >= 1
            if req_no not in self.verified:
                assert self.left.get(buyer, 0) >= amount
                self.left[buyer] -= amount
                self.verified[req_no] = self.verify_mode
                self.verified_amount[req_no] = amount
            status = self.verified[req_no]
            node = {**ok, "out_request_no": req_no, "consume_status": status}
            if status == "SUCCEEDED":
                node.update(consumed=self.verified_amount[req_no], remaining=self.left.get(buyer, 0))
        elif name == "quota.refresh":
            req_no = biz["out_request_no"]
            assert buyer
            if req_no in self.verified:
                status = self.verified[req_no]
                node = {**ok, "out_request_no": req_no, "consume_status": status, "quota_unit": "COUNT"}
                if status == "SUCCEEDED":
                    node.update(consumed=self.verified_amount.get(req_no, 1), remaining=self.left.get(buyer, 0))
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
    m = add_merchant(db, "alipayVibe", ALI_CFG)
    u = register(client)
    return fake, u, new_order(client, db, u["h"]), m


def pay(client, u, order, ua=PC_UA, return_url="") -> dict:
    body = {"pay_type": "alipay"}
    if return_url:
        body["return_url"] = return_url
    return client.post(
        f"/api/v1/orders/{order.order_no}/pay", json=body, headers={**u["h"], "user-agent": ua}
    ).json()


def check(client, u, order):
    client.post(f"/api/v1/orders/{order.order_no}/check", headers=u["h"])


def test_vibe_purchase_verify_and_fulfil(client, db, monkeypatch):
    fake, u, o, _ = setup(client, db, monkeypatch)
    buyer = str(u["user"]["id"])
    fake.left[buyer] = 2  # 以前买过、还没用掉的次数：不能算成这一单

    act = pay(client, u, o, return_url="https://maikeai.cn/pay/" + o.order_no)["action"]
    # 按订单金额 199 元锁定 S199；二维码用 purchase_qr_code，手机唤起用 purchase_url
    assert act["type"] == "qrcode" and act["method"] == "alipay_vibe"
    assert act["code"] == f"https://mobilecodec.alipay.com/show.htm?sku=S199&b={buyer}"
    assert act["url"] == f"alipays://platformapi/startapp?appId=2021006180624128&sku=S199&b={buyer}"
    assert fake.last_biz["purchase.create"]["callback_url"] == "https://maikeai.cn/pay/" + o.order_no
    assert act["info"]["vibe"]["sku_id"] == "S199"
    assert act["info"]["vibe"]["count"] == 1 and act["info"]["vibe"]["baseline"] == 2

    # 还没买：剩余次数没变，不核销、不入账
    check(client, u, o)
    db.refresh(o)
    assert o.status == 0 and "quota.verify" not in fake.calls

    # 买了一次：多出 1 次，核销 1 次并直接 SUCCEEDED 入账，不再多调一次 quota.refresh
    fake.left[buyer] += 1
    refresh_before = fake.calls.count("quota.refresh")
    check(client, u, o)
    db.refresh(o)
    assert o.status == 1 and o.pay_channel == "alipayVibe" and o.channel_trade_no == o.order_no
    assert fake.verified == {o.order_no: "SUCCEEDED"} and fake.left[buyer] == 2
    assert fake.calls.count("quota.refresh") == refresh_before + 1  # 只在核销前查了一次
    ws = db.scalar(select(Workspace).where(Workspace.owner_id == u["user"]["id"]))
    sub = db.scalar(select(WorkspaceSubscription).where(WorkspaceSubscription.workspace_id == ws.id))
    assert sub is not None and abs((sub.expire_at - o.paid_at).total_seconds() - 30 * 86400) < 1

    # 再查几次：不会再核销
    for _ in range(2):
        check(client, u, o)
    assert fake.calls.count("quota.verify") == 1 and fake.left[buyer] == 2


def test_vibe_auto_settle_on_order_poll(client, db, monkeypatch):
    """收银台每 3 秒轮询 GET /orders/{no} 时自动查单核销，无需手动点刷新。"""
    fake, u, o, _ = setup(client, db, monkeypatch)
    buyer = str(u["user"]["id"])
    pay(client, u, o, return_url="http://127.0.0.1:5273/pay/" + o.order_no)
    # 非 https 的 return_url 不传 callback_url，避免被支付宝拒绝
    assert "callback_url" not in fake.last_biz["purchase.create"]
    fake.left[buyer] = 1
    r = client.get(f"/api/v1/orders/{o.order_no}", headers=u["h"]).json()
    assert r["status"] == 1 and fake.calls.count("quota.verify") == 1


def test_vibe_processing_then_refresh(client, db, monkeypatch):
    """quota.verify 返回 PROCESSING 时不重复扣次，下次查单靠 quota.refresh 拿原 out_request_no 收口。"""
    fake, u, o, _ = setup(client, db, monkeypatch)
    buyer = str(u["user"]["id"])
    fake.verify_mode = "PROCESSING"
    pay(client, u, o)
    fake.left[buyer] = 1
    check(client, u, o)
    db.refresh(o)
    assert o.status == 0 and fake.calls.count("quota.verify") == 1

    # 仍是 PROCESSING 时绝不重复调用 quota.verify
    check(client, u, o)
    db.refresh(o)
    assert o.status == 0 and fake.calls.count("quota.verify") == 1

    # 支付宝处理完成变为 SUCCEEDED，下次查单通过 quota.refresh 入账
    fake.verified[o.order_no] = "SUCCEEDED"
    check(client, u, o)
    db.refresh(o)
    assert o.status == 1 and fake.calls.count("quota.verify") == 1 and fake.left[buyer] == 0


def test_vibe_recovers_after_verify(client, db, monkeypatch):
    """核销做完了但入账前断了：下次查单先查核销结果，直接入账，不再扣次数。"""
    fake, u, o, _ = setup(client, db, monkeypatch)
    buyer = str(u["user"]["id"])
    pay(client, u, o)
    fake.verified[o.order_no] = "SUCCEEDED"
    check(client, u, o)
    db.refresh(o)
    assert o.status == 1 and "quota.verify" not in fake.calls and fake.left.get(buyer, 0) == 0


def test_vibe_rejects_disabled_product_and_admin_test_connection(client, db, monkeypatch):
    """商品未启用时阻止下单；后台测试连接真实调用 charge.query 并返回档位与状态。"""
    fake, u, o, m = setup(client, db, monkeypatch)
    admin = register(client, phone="13900009999")
    make_admin(db, admin["user"]["id"])

    # 启用状态：后台测试连接成功并回显档位 SKU
    ok_res = client.post(f"/api/v1/admin/merchants/{m.id}/test", headers=admin["h"]).json()
    assert ok_res["ok"] and "S199" in ok_res["message"] and "199.00" in ok_res["message"]

    # 商品待审核：后台测试连接给出明确提示，用户下单也被拒绝
    fake.capability_status = "PENDING"
    bad_res = client.post(f"/api/v1/admin/merchants/{m.id}/test", headers=admin["h"]).json()
    assert not bad_res["ok"] and "审核" in bad_res["message"]
    r = client.post(f"/api/v1/orders/{o.order_no}/pay", json={"pay_type": "alipay"}, headers={**u["h"], "user-agent": PC_UA})
    assert r.status_code == 400 and "审核" in r.text


def test_alipay_only_cashier(client, db, monkeypatch):
    """后台「收银台只用支付宝」（站点默认开着）：只列支付宝，微信、转账、余额都不能发起。"""
    from api.core import site
    site.put(db, "billing", {**site.get(db, "billing"), "alipay_only": True, "balance_pay_enabled": True})
    site.put(db, "bank", {**site.get(db, "bank"), "enabled": True})
    db.commit()
    fake, u, o, _ = setup(client, db, monkeypatch)
    opts = client.get(f"/api/v1/orders/{o.order_no}/pay-options", headers={**u["h"], "user-agent": PC_UA}).json()["options"]
    assert [x["type"] for x in opts] == ["alipay"] and opts[0]["available"]
    for pay_type in ("wechat", "bank", "balance"):
        r = client.post(f"/api/v1/orders/{o.order_no}/pay", json={"pay_type": pay_type}, headers={**u["h"], "user-agent": PC_UA})
        assert r.status_code == 400 and "只支持支付宝" in r.text, r.text
    assert pay(client, u, o)["action"]["method"] == "alipay_vibe"


def test_vibe_tier_map_and_scenes(client, db, monkeypatch):
    fake = FakeVibe()
    patch_http(monkeypatch, alipay_mod, fake.handler)
    add_merchant(db, "alipayVibe", {**ALI_CFG, "tier_map": json.dumps({"starter_30": {"sku_id": "S499", "count": 3}})})
    u = register(client)
    o = new_order(client, db, u["h"])
    # 后台指定了档位：不按金额找，次数用后台写的
    act = pay(client, u, o, IOS_UA)["action"]
    assert act["type"] == "qrcode" and "sku=S499" in act["code"] and act["info"]["vibe"]["count"] == 3
    assert "charge.query" not in fake.calls
    # 微信里打不开支付宝链接：不走次数包
    act = pay(client, u, o, WX_UA)["action"]
    assert act["type"] == "guide"


def test_vibe_gbk_response_signature_verification(client, db, monkeypatch):
    """支付宝网关返回 text/html;charset=GBK 且包含中文档位名时，响应验签仍能正常通过。"""
    def gbk_handler(req: httpx.Request) -> httpx.Response:
        assert "charset=utf-8" in str(req.url)
        node = {
            "code": "10000",
            "msg": "Success",
            "capability_status": "ENABLED",
            "billing_mode": "QUANTITY",
            "quota_unit": "COUNT",
            "charging_options": [{"sku_id": "S199", "display_name": "入门版", "price": "199.00", "quota_amount": 100}],
        }
        node_bytes = json.dumps(node, ensure_ascii=False, separators=(",", ":")).encode("gbk")
        sig = rsa.sign(_plat_pri, node_bytes)
        body = b'{"alipay_aipay_nowpaydirect_charge_query_response":' + node_bytes + b',"sign":"' + sig.encode("ascii") + b'"}'
        return httpx.Response(200, content=body, headers={"content-type": "text/html;charset=GBK"})

    patch_http(monkeypatch, alipay_mod, gbk_handler)
    m = add_merchant(db, "alipayVibe", ALI_CFG)
    from api.payments import service as pay_svc
    ch = pay_svc.channel_of(m)
    ok, msg = ch.test_connection()
    assert ok and "入门版" in msg and "S199" in msg
    assert ch.tiers()[0]["count"] == 100
