"""支付渠道：签名验签、回调入账只生效一次、按环境选渠道。密钥都是测试时现生成的。"""
from __future__ import annotations

import base64
import json
import os
import time
import types
import urllib.parse

import httpx
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa as rsa_gen
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from sqlalchemy import func, select

from api.models import (
    Merchant,
    Message,
    Order,
    Plan,
    WalletLedger,
    Workspace,
    WorkspaceSubscription,
)
from api.payments import rsa
from api.payments import service as pay
from api.payments.shengpay import sign_string

from .helpers import register

WX_UA = "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) MicroMessenger/8.0.47"
IOS_UA = "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) Safari/604.1"
PC_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/120"


def keypair(bits=2048) -> tuple[str, str]:
    k = rsa_gen.generate_private_key(public_exponent=65537, key_size=bits)
    pri = k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                          serialization.NoEncryption()).decode()
    pub = k.public_key().public_bytes(serialization.Encoding.PEM,
                                      serialization.PublicFormat.SubjectPublicKeyInfo).decode()
    return pri, pub


MCH_PRI, MCH_PUB = keypair()
PLAT_PRI, PLAT_PUB = keypair()
_mch_pub, _plat_pri = rsa.load_public(MCH_PUB), rsa.load_private(PLAT_PRI)


def add_merchant(db, channel: str, config: dict, priority=0, methods=None) -> Merchant:
    m = Merchant(channel=channel, name=f"测试{channel}", config_enc="", enabled=True, priority=priority,
                 methods=",".join(methods) if methods else None)
    pay.save_merchant_config(m, config)
    db.add(m)
    db.commit()
    return m


def new_order(client, db, h) -> Order:
    pid = db.scalar(select(Plan.id).where(Plan.code == "starter_30"))
    no = client.post("/api/v1/orders", json={"kind": "plan", "plan_id": pid}, headers=h).json()["order_no"]
    return db.scalar(select(Order).where(Order.order_no == no))


def patch_http(monkeypatch, module, handler):
    def factory(**kw):
        return httpx.Client(transport=httpx.MockTransport(handler), **kw)
    monkeypatch.setattr(module, "httpx", types.SimpleNamespace(Client=factory, HTTPError=httpx.HTTPError))


def ledger_count(db, ref):
    return db.scalar(select(func.count()).select_from(Order).where(Order.order_no == ref, Order.status == 1))


# ───────────────────────── 支付宝 ─────────────────────────
ALI_CFG = {"app_id": "2021000000000001", "app_private_key": MCH_PRI, "alipay_public_key": PLAT_PUB}


def alipay_form(order_no, amount="199.00", status="TRADE_SUCCESS", trade_no="2026111822001") -> bytes:
    form = {"app_id": ALI_CFG["app_id"], "out_trade_no": order_no, "total_amount": amount, "trade_status": status,
            "trade_no": trade_no, "notify_time": "2026-11-18 12:00:00", "charset": "utf-8", "sign_type": "RSA2"}
    form["sign"] = rsa.sign(_plat_pri, rsa.sorted_query(form, skip=("sign", "sign_type")))
    return urllib.parse.urlencode(form).encode()


def test_alipay_notify_idempotent(client, db):
    m = add_merchant(db, "alipay", ALI_CFG)
    u = register(client)
    o = new_order(client, db, u["h"])
    url = f"/api/v1/pay/notify/alipay/{m.id}"
    ct = {"content-type": "application/x-www-form-urlencoded"}
    bad = alipay_form(o.order_no).replace(b"199.00", b"0.01")
    assert client.post(url, content=bad, headers=ct).text == "fail"
    for _ in range(3):
        r = client.post(url, content=alipay_form(o.order_no), headers=ct)
        assert r.text == "success"
    db.refresh(o)
    assert o.status == 1 and o.pay_channel == "alipay" and o.channel_trade_no == "2026111822001"
    workspace = db.scalar(select(Workspace).where(Workspace.owner_id == u["user"]["id"]))
    sub = db.scalar(
        select(WorkspaceSubscription).where(WorkspaceSubscription.workspace_id == workspace.id)
    )
    first_expire = sub.expire_at
    assert abs((sub.expire_at - o.paid_at).total_seconds() - 30 * 86400) < 1
    # 另一笔支付单号再次付款 → 不重复发货，提醒管理员
    client.post(url, content=alipay_form(o.order_no, trade_no="2026111822999"), headers=ct)
    db.refresh(sub)
    assert sub.expire_at == first_expire


def test_alipay_amount_mismatch(client, db):
    m = add_merchant(db, "alipay", ALI_CFG)
    u = register(client)
    o = new_order(client, db, u["h"])
    client.post(f"/api/v1/pay/notify/alipay/{m.id}", content=alipay_form(o.order_no, amount="1.00"),
                headers={"content-type": "application/x-www-form-urlencoded"})
    db.refresh(o)
    assert o.status == 0 and o.amount_mismatch


def test_alipay_create_f2f_and_wap(client, db, monkeypatch):
    from api.payments import alipay as mod

    def handler(req: httpx.Request):
        params = dict(urllib.parse.parse_qsl(req.content.decode()))
        assert rsa.verify(_mch_pub, rsa.sorted_query(params), params["sign"])
        assert params["method"] == "alipay.trade.precreate"
        node = json.dumps({"code": "10000", "msg": "Success", "out_trade_no": "x", "qr_code": "https://qr.alipay.com/bax1"},
                          separators=(",", ":"))
        body = '{"alipay_trade_precreate_response":' + node + ',"sign":"' + rsa.sign(_plat_pri, node) + '"}'
        return httpx.Response(200, text=body)
    patch_http(monkeypatch, mod, handler)
    add_merchant(db, "alipay", ALI_CFG)
    u = register(client)
    o = new_order(client, db, u["h"])
    act = client.post(f"/api/v1/orders/{o.order_no}/pay", json={"pay_type": "alipay"},
                      headers={**u["h"], "user-agent": PC_UA}).json()["action"]
    assert act["type"] == "qrcode" and act["code"] == "https://qr.alipay.com/bax1"
    assert act["url"].startswith("alipays://platformapi/startapp?saId=10000007&qrcode=")
    act = client.post(f"/api/v1/orders/{o.order_no}/pay", json={"pay_type": "alipay", "return_url": "https://w.example/o"},
                      headers={**u["h"], "user-agent": IOS_UA}).json()["action"]
    assert act["type"] == "redirect" and "alipay.trade.wap.pay" in act["url"]
    q = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(act["url"]).query))
    assert rsa.verify(_mch_pub, rsa.sorted_query(q), q["sign"])
    # 微信里选支付宝 → 引导去浏览器
    act = client.post(f"/api/v1/orders/{o.order_no}/pay", json={"pay_type": "alipay"},
                      headers={**u["h"], "user-agent": WX_UA}).json()["action"]
    assert act["type"] == "guide"


def test_alipay_tampered_response_rejected(client, db, monkeypatch):
    from api.payments import alipay as mod

    def handler(req):
        node = '{"code":"10000","qr_code":"https://evil"}'
        return httpx.Response(200, text='{"alipay_trade_precreate_response":' + node + ',"sign":"' +
                              rsa.sign(_plat_pri, '{"code":"10000","qr_code":"https://ok"}') + '"}')
    patch_http(monkeypatch, mod, handler)
    add_merchant(db, "alipay", ALI_CFG)
    os.environ["ENABLE_MOCK_PAY"] = "1"
    u = register(client)
    o = new_order(client, db, u["h"])
    r = client.post(f"/api/v1/orders/{o.order_no}/pay", json={"pay_type": "alipay"}, headers={**u["h"], "user-agent": PC_UA})
    assert r.status_code == 400 and r.json()["error"]["code"] == "pay_create_failed"


# ───────────────────────── 微信支付 ─────────────────────────
APIV3 = "0123456789abcdef0123456789abcdef"
WX_CFG = {"mchid": "1900000001", "appid": "wx1234567890", "apiv3_key": APIV3, "serial_no": "ABC123",
          "private_key": MCH_PRI, "wechatpay_public_key": PLAT_PUB, "wechatpay_public_key_id": "PUB_KEY_ID_01"}


def wx_signed_headers(body: str) -> dict:
    ts, nonce = str(int(time.time())), "n" + os.urandom(6).hex()
    return {"Wechatpay-Timestamp": ts, "Wechatpay-Nonce": nonce, "Wechatpay-Serial": "PUB_KEY_ID_01",
            "Wechatpay-Signature": rsa.sign(_plat_pri, f"{ts}\n{nonce}\n{body}\n"), "content-type": "application/json"}


def wx_notify_body(order_no, total=19900, state="SUCCESS") -> str:
    data = {"mchid": WX_CFG["mchid"], "appid": WX_CFG["appid"], "out_trade_no": order_no, "transaction_id": "4200001",
            "trade_state": state, "amount": {"total": total, "payer_total": total, "currency": "CNY"}}
    nonce = "abcdefghijkl"
    ct = AESGCM(APIV3.encode()).encrypt(nonce.encode(), json.dumps(data).encode(), b"transaction")
    return json.dumps({"id": "evt1", "event_type": "TRANSACTION.SUCCESS", "resource_type": "encrypt-resource",
                       "resource": {"algorithm": "AEAD_AES_256_GCM", "ciphertext": base64.b64encode(ct).decode(),
                                    "nonce": nonce, "associated_data": "transaction"}})


def test_wechat_notify(client, db):
    m = add_merchant(db, "wechat", WX_CFG)
    u = register(client)
    o = new_order(client, db, u["h"])
    url = f"/api/v1/pay/notify/wechat/{m.id}"
    body = wx_notify_body(o.order_no)
    h = wx_signed_headers(body)
    bad = dict(h, **{"Wechatpay-Signature": rsa.sign(_plat_pri, "x")})
    assert client.post(url, content=body, headers=bad).status_code == 400
    for _ in range(2):
        r = client.post(url, content=body, headers=h)
        assert r.status_code == 200 and r.text == ""
    db.refresh(o)
    assert o.status == 1 and o.channel_trade_no == "4200001"


def test_wechat_native_h5_jsapi(client, db, monkeypatch):
    from api.payments import wechat as mod
    seen = []

    def handler(req: httpx.Request):
        auth = req.headers["authorization"]
        assert auth.startswith("WECHATPAY2-SHA256-RSA2048 ")
        f = dict(x.split("=", 1) for x in auth.split(" ", 1)[1].split(","))
        f = {k: v.strip('"') for k, v in f.items()}
        body = req.content.decode()
        msg = f"{req.method}\n{req.url.raw_path.decode()}\n{f['timestamp']}\n{f['nonce_str']}\n{body}\n"
        assert rsa.verify(_mch_pub, msg, f["signature"])
        seen.append(req.url.path)
        if req.url.path.endswith("/native"):
            out = {"code_url": "weixin://wxpay/bizpayurl?pr=abc"}
        elif req.url.path.endswith("/h5"):
            out = {"h5_url": "https://wx.tenpay.com/cgi-bin/mmpayweb-bin/checkmweb?prepay_id=wx1"}
        else:
            assert json.loads(body)["payer"]["openid"] == "oUser1"
            out = {"prepay_id": "wx201410272009395522657a690389285100"}
        text = json.dumps(out)
        return httpx.Response(200, text=text, headers=wx_signed_headers(text))
    patch_http(monkeypatch, mod, handler)
    add_merchant(db, "wechat", {**WX_CFG, "app_secret": "s3cret"})
    u = register(client)
    o = new_order(client, db, u["h"])
    act = client.post(f"/api/v1/orders/{o.order_no}/pay", json={"pay_type": "wechat"},
                      headers={**u["h"], "user-agent": PC_UA}).json()["action"]
    assert act["type"] == "qrcode" and act["code"].startswith("weixin://")
    act = client.post(f"/api/v1/orders/{o.order_no}/pay", json={"pay_type": "wechat", "return_url": "https://w.example/r"},
                      headers={**u["h"], "user-agent": IOS_UA}).json()["action"]
    assert act["type"] == "redirect" and "redirect_url=https%3A%2F%2Fw.example%2Fr" in act["url"]
    # 微信内没 openid → 先去授权
    act = client.post(f"/api/v1/orders/{o.order_no}/pay", json={"pay_type": "wechat"},
                      headers={**u["h"], "user-agent": WX_UA}).json()["action"]
    assert act["type"] == "redirect" and act["method"] == "jsapi_oauth" and "/api/v1/pay/wechat/oauth?" in act["url"]
    from api.payments.router import make_openid_token
    token = make_openid_token("oUser1", 1)
    act = client.post(f"/api/v1/orders/{o.order_no}/pay", json={"pay_type": "wechat", "openid_token": token},
                      headers={**u["h"], "user-agent": WX_UA}).json()["action"]
    assert act["type"] == "jsapi" and act["params"]["package"].startswith("prepay_id=")
    p = act["params"]
    assert rsa.verify(_mch_pub, f"{p['appId']}\n{p['timeStamp']}\n{p['nonceStr']}\n{p['package']}\n", p["paySign"])


# ───────────────────────── 盛付通 ─────────────────────────
SP_CFG = {"mch_id": "88010055", "private_key": MCH_PRI, "platform_public_key": PLAT_PUB}


def test_shengpay_notify_and_create(client, db, monkeypatch):
    from api.payments import shengpay as mod

    def handler(req: httpx.Request):
        data = json.loads(req.content)
        assert rsa.verify(_mch_pub, sign_string(data), data["sign"], "SHA1")
        assert data["tradeType"] in ("wx_native", "wx_wap") and data["totalFee"] == 19900
        out = {"returnCode": "SUCCESS", "resultCode": "SUCCESS", "mchId": "88010055", "status": "PAY_INIT",
               "payInfo": "weixin://wxpay/bizpayurl?pr=sp" if data["tradeType"] == "wx_native" else "https://h5.example/pay"}
        out["sign"] = rsa.sign(_plat_pri, sign_string(out), "SHA1")
        return httpx.Response(200, json=out)
    patch_http(monkeypatch, mod, handler)
    m = add_merchant(db, "shengpay", SP_CFG)
    u = register(client)
    o = new_order(client, db, u["h"])
    act = client.post(f"/api/v1/orders/{o.order_no}/pay", json={"pay_type": "wechat"},
                      headers={**u["h"], "user-agent": WX_UA}).json()["action"]
    assert act["type"] == "qrcode"  # 没配公众号时微信内退回扫码
    act = client.post(f"/api/v1/orders/{o.order_no}/pay", json={"pay_type": "wechat"},
                      headers={**u["h"], "user-agent": IOS_UA}).json()["action"]
    assert act["type"] == "redirect" and act["url"] == "https://h5.example/pay"
    note = {"mchId": "88010055", "outTradeNo": o.order_no, "transactionId": "SP001", "totalFee": 19900,
            "status": "PAY_SUCCESS", "nonceStr": "abc", "signType": "RSA"}
    note["sign"] = rsa.sign(_plat_pri, sign_string(note), "SHA1")
    url = f"/api/v1/pay/notify/shengpay/{m.id}"
    assert client.post(url, json={**note, "totalFee": 1}).text == "FAIL"
    assert client.post(url, json=note).text == "SUCCESS"
    assert client.post(url, json=note).text == "SUCCESS"
    db.refresh(o)
    assert o.status == 1 and o.pay_channel == "shengpay"


# ───────────────────────── 拉卡拉 ─────────────────────────
LKL_CFG = {"appid": "OP00000003", "serial_no": "00dfba8194c41b84cf", "merchant_no": "822290070111135",
           "term_no": "29034705", "private_key": MCH_PRI, "platform_cert": PLAT_PUB}


def lkl_auth(body: str) -> str:
    ts, nonce = str(int(time.time())), "abcdefghijkl"
    sig = rsa.sign(_plat_pri, f"{ts}\n{nonce}\n{body}\n")
    return f'LKLAPI-SHA256withRSA timestamp="{ts}",nonce_str="{nonce}",signature="{sig}"'


def test_lakala_create_and_notify(client, db, monkeypatch):
    from api.payments import lakala as mod
    from api.payments.lakala import parse_auth

    def handler(req: httpx.Request):
        f = parse_auth(req.headers["authorization"])
        body = req.content.decode()
        assert rsa.verify(_mch_pub, f"{f['appid']}\n{f['serial_no']}\n{f['timestamp']}\n{f['nonce_str']}\n{body}\n",
                          f["signature"])
        data = json.loads(body)["req_data"]
        if req.url.path.endswith("/preorder"):
            assert data["trans_type"] == "41" and data["account_type"] == "ALIPAY" and data["total_amount"] == "19900"
            out = {"code": "BBS00000", "msg": "成功", "resp_data": {"acc_resp_fields": {"code": "https://qr.alipay.com/lkl"}}}
        else:
            assert req.url.path.endswith("/special_create")
            out = {"code": "000000", "msg": "成功", "resp_data": {"counter_url": "https://q.lakala.com/c/1"}}
        text = json.dumps(out, ensure_ascii=False)
        ts, nonce = str(int(time.time())), "zzzzzzzzzzzz"
        sig = rsa.sign(_plat_pri, f"{LKL_CFG['appid']}\n{LKL_CFG['serial_no']}\n{ts}\n{nonce}\n{text}\n")
        return httpx.Response(200, text=text, headers={"Lklapi-Appid": LKL_CFG["appid"], "Lklapi-Serial": LKL_CFG["serial_no"],
                                                       "Lklapi-Timestamp": ts, "Lklapi-Nonce": nonce, "Lklapi-Signature": sig})
    patch_http(monkeypatch, mod, handler)
    m = add_merchant(db, "lakalapay", LKL_CFG)
    u = register(client)
    o = new_order(client, db, u["h"])
    act = client.post(f"/api/v1/orders/{o.order_no}/pay", json={"pay_type": "alipay"},
                      headers={**u["h"], "user-agent": PC_UA}).json()["action"]
    assert act["type"] == "qrcode" and act["code"] == "https://qr.alipay.com/lkl"
    act = client.post(f"/api/v1/orders/{o.order_no}/pay", json={"pay_type": "wechat"},
                      headers={**u["h"], "user-agent": IOS_UA}).json()["action"]
    assert act == {"type": "redirect", "url": "https://q.lakala.com/c/1", "method": "counter"}
    body = json.dumps({"out_trade_no": o.order_no, "trade_no": "LKL01", "trade_status": "SUCCESS",
                       "total_amount": "19900", "account_type": "ALIPAY"})
    url = f"/api/v1/pay/notify/lakalapay/{m.id}"
    r = client.post(url, content=body, headers={"authorization": lkl_auth(body + " ")})
    assert r.json()["code"] == "FAIL"
    r = client.post(url, content=body, headers={"authorization": lkl_auth(body)})
    assert r.json() == {"code": "SUCCESS", "message": "执行成功"}
    db.refresh(o)
    assert o.status == 1 and o.channel_trade_no == "LKL01"


# ───────────────────────── 路由与杂项 ─────────────────────────
def test_routing_priority_and_limits(client, db):
    low = add_merchant(db, "shengpay", SP_CFG, priority=1)
    high = add_merchant(db, "lakalapay", LKL_CFG, priority=9)
    from api.payments.scene import detect
    cands = pay.candidates(db, "alipay", detect(PC_UA), 19900)
    assert [m.id for m, _, _ in cands] == [high.id, low.id]
    high.max_cents = 1000
    db.commit()
    assert [m.id for m, _, _ in pay.candidates(db, "alipay", detect(PC_UA), 19900)] == [low.id]
    low.time_start, low.time_end = "03:00", "03:01"
    db.commit()
    assert pay.candidates(db, "alipay", detect(PC_UA), 19900) == []


def test_unknown_merchant_and_bad_signature_logged(client, db):
    r = client.post("/api/v1/pay/notify/alipay/999", content=b"a=1")
    assert r.status_code == 404
    from api.models import PayNotify
    assert db.scalar(select(func.count()).select_from(PayNotify)) == 1


def test_rsa_formats():
    bare = "".join(MCH_PRI.strip().splitlines()[1:-1])
    k = rsa.load_private(bare)
    sig = rsa.sign(k, "hello")
    assert rsa.verify(rsa.load_public("".join(MCH_PUB.strip().splitlines()[1:-1])), "hello", sig)


@pytest.mark.parametrize("ua,kind", [(WX_UA, "wechat"), (IOS_UA, "mobile"), (PC_UA, "desktop"),
                                     ("Mozilla/5.0 AlipayClient/10.5", "alipay")])
def test_scene_detect(ua, kind):
    from api.payments.scene import detect
    assert detect(ua).kind == kind


def test_messages_have_staff_alert(client, db):
    from api.core.crypto import hash_password
    from api.models import User
    admin = User(phone="10000000001", password_hash=hash_password("x"), role="admin")
    db.add(admin)
    db.commit()
    m = add_merchant(db, "alipay", ALI_CFG)
    u = register(client)
    o = new_order(client, db, u["h"])
    ct = {"content-type": "application/x-www-form-urlencoded"}
    client.post(f"/api/v1/pay/notify/alipay/{m.id}", content=alipay_form(o.order_no), headers=ct)
    client.post(f"/api/v1/pay/notify/alipay/{m.id}", content=alipay_form(o.order_no, trade_no="T2"), headers=ct)
    titles = list(db.scalars(select(Message.title).where(Message.user_id == admin.id)))
    assert "重复支付" in titles
    assert db.scalar(select(func.count()).select_from(WalletLedger)) == 0
