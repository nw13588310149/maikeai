"""微信支付 APIv3（直连商户）：Native、H5、JSAPI（公众号）、APP。

请求签名：Authorization: WECHATPAY2-SHA256-RSA2048 mchid,nonce_str,timestamp,serial_no,signature，
待签串 = METHOD\\nURL\\nTIMESTAMP\\nNONCE\\nBODY\\n。
应答/回调验签：Wechatpay-Timestamp/Nonce/Signature/Serial 头，待签串 = TS\\nNONCE\\nBODY\\n，
用“微信支付公钥”（新商户）或平台证书验签。回调 resource 用 APIv3 密钥 AES-256-GCM 解密。
"""
from __future__ import annotations

import base64
import json
import time
import urllib.parse
from datetime import datetime, timedelta

import httpx
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from ..core.crypto import random_token
from ..core.util import CN_TZ
from . import rsa
from .base import OrderInfo, PayAction, PaymentChannel, PaymentError, PayResult, RefundResult, Scene, SignatureError

API = "https://api.mch.weixin.qq.com"

STATUS = {"SUCCESS": "paid", "REFUND": "paid", "NOTPAY": "pending", "USERPAYING": "pending",
          "CLOSED": "closed", "REVOKED": "closed", "PAYERROR": "closed"}


def _headers_ci(headers) -> dict[str, str]:
    return {k.lower(): v for k, v in dict(headers).items()}


class WechatChannel(PaymentChannel):
    code = "wechat"
    name = "微信支付官方"
    METHODS = {"native": "Native（扫码）", "h5": "H5（手机浏览器）", "jsapi": "JSAPI（微信内）"}
    CONFIG_FIELDS = [
        {"key": "mchid", "label": "商户号", "required": True},
        {"key": "appid", "label": "公众号 AppID", "required": True, "help": "已与商户号关联的公众号或服务号"},
        {"key": "app_secret", "label": "公众号 AppSecret", "secret": True, "help": "微信内支付需要获取 openid"},
        {"key": "apiv3_key", "label": "APIv3 密钥", "required": True, "secret": True},
        {"key": "serial_no", "label": "商户 API 证书序列号", "required": True},
        {"key": "private_key", "label": "商户 API 证书私钥（apiclient_key.pem）", "required": True, "secret": True,
         "type": "textarea"},
        {"key": "wechatpay_public_key", "label": "微信支付公钥（或平台证书）", "required": True, "type": "textarea"},
        {"key": "wechatpay_public_key_id", "label": "微信支付公钥 ID", "help": "以 PUB_KEY_ID_ 开头；用平台证书时填证书序列号"},
    ]

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        c = self.config
        self.mchid = c.get("mchid", "")
        self.appid = c.get("appid", "")
        self._pri = rsa.load_private(c.get("private_key", ""))
        self._pub = rsa.load_public(c.get("wechatpay_public_key", ""))
        self._http = httpx.Client(base_url=API, timeout=15)

    # ───────── 选择方式 ─────────
    def method_for(self, pay_type: str, scene: Scene) -> str | None:
        if pay_type != "wechat" or scene.kind in ("alipay", "app"):
            return None
        if scene.kind == "wechat":
            if self.has("jsapi") and (scene.openid or self.config.get("app_secret")):
                return "jsapi"
            return "native" if self.has("native") else None
        if scene.kind == "mobile" and self.has("h5"):
            return "h5"
        return "native" if self.has("native") else None

    # ───────── 签名 ─────────
    def _auth(self, method: str, url: str, body: str) -> str:
        ts, nonce = str(int(time.time())), random_token(16)
        sig = rsa.sign(self._pri, f"{method}\n{url}\n{ts}\n{nonce}\n{body}\n")
        return (f'WECHATPAY2-SHA256-RSA2048 mchid="{self.mchid}",nonce_str="{nonce}",timestamp="{ts}",'
                f'serial_no="{self.config.get("serial_no", "")}",signature="{sig}"')

    def _verify(self, headers, body: str) -> bool:
        h = _headers_ci(headers)
        ts, nonce, sig = h.get("wechatpay-timestamp"), h.get("wechatpay-nonce"), h.get("wechatpay-signature")
        if not (ts and nonce and sig):
            return False
        if abs(time.time() - int(ts)) > 300:
            return False
        if h.get("wechatpay-signature", "").startswith("WECHATPAY/SIGNTEST/"):
            return False
        expect = self.config.get("wechatpay_public_key_id")
        if expect and h.get("wechatpay-serial") and h["wechatpay-serial"] != expect:
            return False
        return rsa.verify(self._pub, f"{ts}\n{nonce}\n{body}\n", sig)

    def _call(self, method: str, path: str, payload: dict | None = None, *, verify: bool = True) -> tuple[int, dict]:
        body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")) if payload is not None else ""
        headers = {"Authorization": self._auth(method, path, body), "Accept": "application/json",
                   "Content-Type": "application/json", "User-Agent": "maike-api/1.0"}
        try:
            r = self._http.request(method, path, content=body.encode() if body else None, headers=headers)
        except httpx.HTTPError as e:
            raise PaymentError("微信支付接口暂时不可用") from e
        text = r.text
        if r.status_code < 300 and verify and text and not self._verify(r.headers, text):
            raise PaymentError("微信支付应答验签失败")
        data = json.loads(text) if text else {}
        if r.status_code >= 300:
            raise PaymentError(data.get("message") or f"微信支付返回 {r.status_code}", )
        return r.status_code, data

    @staticmethod
    def _expire(order: OrderInfo) -> str:
        at = (order.expire_at.replace(tzinfo=None) + timedelta(hours=8)) if order.expire_at else \
            datetime.now(CN_TZ).replace(tzinfo=None) + timedelta(minutes=30)
        return at.strftime("%Y-%m-%dT%H:%M:%S+08:00")

    def _order_body(self, order: OrderInfo, appid: str) -> dict:
        return {"appid": appid, "mchid": self.mchid, "description": order.subject[:120], "out_trade_no": order.order_no,
                "time_expire": self._expire(order), "notify_url": self.notify_url,
                "amount": {"total": order.amount_cents, "currency": "CNY"}}

    def oauth_url(self, order_no: str, back: str) -> str:
        base = self.notify_url.split("/api/v1/pay/notify")[0]
        q = urllib.parse.urlencode({"merchant": self.merchant_id, "order_no": order_no, "back": back})
        return f"{base}/api/v1/pay/wechat/oauth?{q}"

    def jsapi_params(self, prepay_id: str, appid: str) -> dict:
        ts, nonce = str(int(time.time())), random_token(16)
        pkg = f"prepay_id={prepay_id}"
        sig = rsa.sign(self._pri, f"{appid}\n{ts}\n{nonce}\n{pkg}\n")
        return {"appId": appid, "timeStamp": ts, "nonceStr": nonce, "package": pkg, "signType": "RSA", "paySign": sig}

    # ───────── 下单 ─────────
    def create(self, order: OrderInfo, scene: Scene, method: str) -> PayAction:
        if method == "native":
            _, data = self._call("POST", "/v3/pay/transactions/native", self._order_body(order, self.appid))
            return PayAction(type="qrcode", code=data["code_url"], method="native")
        if method == "h5":
            body = self._order_body(order, self.appid)
            body["scene_info"] = {"payer_client_ip": scene.client_ip or "127.0.0.1",
                                  "h5_info": {"type": "iOS" if scene.os == "ios" else "Android" if scene.os == "android" else "Wap"}}
            _, data = self._call("POST", "/v3/pay/transactions/h5", body)
            url = data["h5_url"]
            if scene.return_url:
                url += "&redirect_url=" + urllib.parse.quote(scene.return_url, safe="")
            return PayAction(type="redirect", url=url, method="h5")
        if method == "jsapi":
            if not scene.openid:
                return PayAction(type="redirect", url=self.oauth_url(order.order_no, scene.return_url), method="jsapi_oauth")
            body = self._order_body(order, self.appid)
            body["payer"] = {"openid": scene.openid}
            _, data = self._call("POST", "/v3/pay/transactions/jsapi", body)
            return PayAction(type="jsapi", params=self.jsapi_params(data["prepay_id"], self.appid), method="jsapi")
        raise PaymentError("不支持的微信支付方式")

    # ───────── 回调 ─────────
    def decrypt_resource(self, res: dict) -> dict:
        key = self.config.get("apiv3_key", "").encode()
        if len(key) != 32:
            raise SignatureError("APIv3 密钥长度应为 32 位")
        plain = AESGCM(key).decrypt(res["nonce"].encode(), base64.b64decode(res["ciphertext"]),
                                    (res.get("associated_data") or "").encode())
        return json.loads(plain)

    def parse_notify(self, headers, body: bytes) -> PayResult:
        text = body.decode("utf-8")
        if not self._verify(headers, text):
            raise SignatureError("微信支付回调签名不正确")
        evt = json.loads(text)
        try:
            data = self.decrypt_resource(evt["resource"])
        except SignatureError:
            raise
        except Exception as e:
            raise SignatureError("回调解密失败") from e
        if data.get("mchid") and data["mchid"] != self.mchid:
            raise SignatureError("商户号不匹配")
        status = STATUS.get(data.get("trade_state", ""), "unknown")
        if evt.get("event_type", "TRANSACTION.SUCCESS").startswith("REFUND."):
            status = "unknown"
        return PayResult(order_no=data.get("out_trade_no", ""), status=status,
                         amount_cents=int((data.get("amount") or {}).get("total") or 0),
                         trade_no=data.get("transaction_id"), raw=data)

    def ack(self, ok: bool) -> tuple[int, str, str]:
        if ok:
            return (200, "", "text/plain")
        return (400, json.dumps({"code": "FAIL", "message": "失败"}, ensure_ascii=False), "application/json")

    # ───────── 查单 / 关单 / 退款 ─────────
    def query(self, order: OrderInfo) -> PayResult:
        path = f"/v3/pay/transactions/out-trade-no/{order.order_no}?mchid={self.mchid}"
        try:
            _, data = self._call("GET", path)
        except PaymentError as e:
            if "不存在" in str(e) or "ORDER_NOT_EXIST" in str(e):
                return PayResult(order_no=order.order_no, status="pending")
            raise
        return PayResult(order_no=order.order_no, status=STATUS.get(data.get("trade_state", ""), "unknown"),
                         amount_cents=int((data.get("amount") or {}).get("total") or 0),
                         trade_no=data.get("transaction_id"), raw=data)

    def close(self, order: OrderInfo) -> None:
        try:
            self._call("POST", f"/v3/pay/transactions/out-trade-no/{order.order_no}/close", {"mchid": self.mchid},
                       verify=False)
        except PaymentError:
            pass

    def refund(self, order: OrderInfo, refund_no: str, amount_cents: int, reason: str) -> RefundResult:
        body = {"out_trade_no": order.order_no, "out_refund_no": refund_no, "reason": reason[:80] or "退款",
                "amount": {"refund": amount_cents, "total": order.paid_cents or order.amount_cents, "currency": "CNY"}}
        try:
            _, data = self._call("POST", "/v3/refund/domestic/refunds", body)
        except PaymentError as e:
            return RefundResult(ok=False, message=str(e))
        st = data.get("status")
        if st in ("SUCCESS", "PROCESSING"):
            return RefundResult(ok=True, pending=st == "PROCESSING", channel_refund_no=data.get("refund_id"), raw=data)
        return RefundResult(ok=False, message=f"退款状态 {st}", raw=data)

    def query_refund(self, order: OrderInfo, refund_no: str) -> RefundResult:
        _, data = self._call("GET", f"/v3/refund/domestic/refunds/{refund_no}")
        st = data.get("status")
        return RefundResult(ok=st in ("SUCCESS", "PROCESSING"), pending=st == "PROCESSING",
                            channel_refund_no=data.get("refund_id"), raw=data,
                            message=None if st in ("SUCCESS", "PROCESSING") else f"退款状态 {st}")


class WechatAppChannel(WechatChannel):
    """微信 APP 支付：appid 换成开放平台移动应用的 AppID，下单返回给 App 调起的参数。"""
    code = "wechatAppPay"
    name = "微信 APP 支付"
    METHODS = {"app": "APP 支付"}
    CONFIG_FIELDS = [dict(f, label="移动应用 AppID", help="开放平台移动应用，需与商户号关联") if f["key"] == "appid" else f
                     for f in WechatChannel.CONFIG_FIELDS if f["key"] != "app_secret"]

    def method_for(self, pay_type: str, scene: Scene) -> str | None:
        return "app" if pay_type == "wechat" and scene.kind == "app" and self.has("app") else None

    def create(self, order: OrderInfo, scene: Scene, method: str) -> PayAction:
        _, data = self._call("POST", "/v3/pay/transactions/app", self._order_body(order, self.appid))
        ts, nonce, prepay = str(int(time.time())), random_token(16), data["prepay_id"]
        sig = rsa.sign(self._pri, f"{self.appid}\n{ts}\n{nonce}\n{prepay}\n")
        return PayAction(type="app", method="app", params={
            "appid": self.appid, "partnerid": self.mchid, "prepayid": prepay, "package": "Sign=WXPay",
            "noncestr": nonce, "timestamp": ts, "sign": sig})
