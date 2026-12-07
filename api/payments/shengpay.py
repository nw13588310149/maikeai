"""盛付通（聚合）：统一下单 /pay/unifiedorder，支持微信 Native/H5/公众号、支付宝扫码/手机网站。

签名：除 sign 外非空参数按 ASCII 排序 k=v&...，SHA1WithRSA（商户 PKCS8 私钥），base64。
应答与回调用盛付通公钥验签；回调为 JSON，应答纯文本 SUCCESS。
"""
from __future__ import annotations

import json
import urllib.parse
from datetime import datetime, timedelta

import httpx

from ..core.crypto import random_code
from ..core.util import CN_TZ
from . import rsa
from .base import OrderInfo, PayAction, PaymentChannel, PaymentError, PayResult, RefundResult, Scene, SignatureError

PROD = "https://mchapi.shengpay.com"
TEST = "https://mchapitest.shengpay.com"

STATUS = {"PAY_SUCCESS": "paid", "REFUND_ING": "paid", "REFUND_SUCCESS": "paid", "REFUND_FAIL": "paid",
          "PAY_INIT": "pending", "PAY_ING": "pending", "PAY_FAIL": "closed", "CLOSED": "closed", "CLOSE": "closed"}


def _str(v) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (dict, list)):
        return json.dumps(v, ensure_ascii=False, separators=(",", ":"))
    return str(v)


def sign_string(params: dict) -> str:
    return "&".join(f"{k}={_str(params[k])}" for k in sorted(params)
                    if k != "sign" and params[k] is not None and params[k] != "")


class ShengpayChannel(PaymentChannel):
    code = "shengpay"
    name = "盛付通"
    METHODS = {"wx_native": "微信扫码", "wx_wap": "微信 H5", "wx_jsapi": "微信公众号",
               "alipay_qr": "支付宝扫码", "alipay_wap": "支付宝手机网站"}
    CONFIG_FIELDS = [
        {"key": "mch_id", "label": "商户号 mchId", "required": True},
        {"key": "sdp_app_id", "label": "应用 ID sdpAppId", "help": "盛付通分配的应用编号，没有可留空"},
        {"key": "private_key", "label": "商户私钥（PKCS8）", "required": True, "secret": True, "type": "textarea"},
        {"key": "platform_public_key", "label": "盛付通公钥", "required": True, "type": "textarea"},
        {"key": "wx_appid", "label": "微信公众号 AppID", "help": "微信内支付使用，需已报备到盛付通"},
        {"key": "wx_secret", "label": "微信公众号 AppSecret", "secret": True},
    ]

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.base = TEST if self.sandbox else PROD
        self._pri = rsa.load_private(self.config.get("private_key", ""))
        self._pub = rsa.load_public(self.config.get("platform_public_key", ""))
        self._http = httpx.Client(base_url=self.base, timeout=15)

    def method_for(self, pay_type: str, scene: Scene) -> str | None:
        if scene.kind == "app":
            return None
        if pay_type == "alipay":
            if scene.kind == "wechat":
                return None
            order = ("alipay_wap", "alipay_qr") if scene.kind in ("alipay", "mobile") else ("alipay_qr",)
        elif pay_type == "wechat":
            if scene.kind == "alipay":
                return None
            if scene.kind == "wechat":
                ok = self.config.get("wx_appid") and (scene.openid or self.config.get("wx_secret"))
                order = ("wx_jsapi", "wx_native") if ok else ("wx_native",)
            elif scene.kind == "mobile":
                order = ("wx_wap", "wx_native")
            else:
                order = ("wx_native",)
        else:
            return None
        return next((m for m in order if self.has(m)), None)

    # ───────── 通讯 ─────────
    def _call(self, path: str, params: dict) -> dict:
        p = {"mchId": self.config["mch_id"], "nonceStr": random_code(24), "signType": "RSA", **params}
        p = {k: v for k, v in p.items() if v is not None and v != ""}
        p["sign"] = rsa.sign(self._pri, sign_string(p), "SHA1")
        try:
            r = self._http.post(path, content=json.dumps(p, ensure_ascii=False).encode(),
                                headers={"Content-Type": "application/json;charset=utf-8"})
        except httpx.HTTPError as e:
            raise PaymentError("盛付通接口暂时不可用") from e
        try:
            data = r.json()
        except ValueError as e:
            raise PaymentError(f"盛付通返回异常（HTTP {r.status_code}）") from e
        if data.get("returnCode") != "SUCCESS":
            raise PaymentError(f"盛付通：{data.get('returnMsg') or '请求失败'}")
        if data.get("sign") and not rsa.verify(self._pub, sign_string(data), data["sign"], "SHA1"):
            raise PaymentError("盛付通应答验签失败")
        return data

    @staticmethod
    def _expire(order: OrderInfo) -> str:
        at = (order.expire_at.replace(tzinfo=None) + timedelta(hours=8)) if order.expire_at else \
            datetime.now(CN_TZ).replace(tzinfo=None) + timedelta(minutes=30)
        return at.strftime("%Y%m%d%H%M%S")

    def oauth_url(self, order_no: str, back: str) -> str:
        base = self.notify_url.split("/api/v1/pay/notify")[0]
        q = urllib.parse.urlencode({"merchant": self.merchant_id, "order_no": order_no, "back": back})
        return f"{base}/api/v1/pay/wechat/oauth?{q}"

    # ───────── 下单 ─────────
    def create(self, order: OrderInfo, scene: Scene, method: str) -> PayAction:
        if method == "wx_jsapi" and not scene.openid:
            return PayAction(type="redirect", url=self.oauth_url(order.order_no, scene.return_url), method="jsapi_oauth")
        extra = {}
        if method == "wx_jsapi":
            extra = {"openId": scene.openid, "appId": self.config.get("wx_appid")}
        params = {"sdpAppId": self.config.get("sdp_app_id"), "outTradeNo": order.order_no,
                  "timeExpire": self._expire(order), "notifyUrl": self.notify_url, "pageUrl": scene.return_url,
                  "totalFee": order.amount_cents, "tradeType": method, "currency": "CNY",
                  "extra": json.dumps(extra, separators=(",", ":")) if extra else None,
                  "body": order.subject[:60], "clientIp": scene.client_ip or "127.0.0.1"}
        if method in ("wx_wap", "alipay_wap"):
            params["sceneInfo"] = json.dumps({"h5_info": {"type": "Wap", "wap_url": scene.return_url or self.base,
                                                          "wap_name": "脉客星球"}}, ensure_ascii=False)
        data = self._call("/pay/unifiedorder", params)
        if data.get("resultCode") not in (None, "SUCCESS"):
            raise PaymentError(f"盛付通下单失败：{data.get('errorCodeDes') or data.get('errorCode') or data.get('returnMsg')}")
        info = data.get("payInfo") or ""
        if method in ("wx_native", "alipay_qr"):
            act = PayAction(type="qrcode", code=info, method=method)
            if method == "alipay_qr" and info.startswith("http"):
                act.url = "alipays://platformapi/startapp?saId=10000007&qrcode=" + urllib.parse.quote(info, safe="")
            return act
        if method == "wx_jsapi":
            try:
                params = json.loads(info)
            except ValueError as e:
                raise PaymentError("盛付通返回的公众号支付参数无法解析") from e
            return PayAction(type="jsapi", params=params, method=method)
        if info.lstrip().startswith("<"):
            return PayAction(type="form", html=info, method=method)
        return PayAction(type="redirect", url=info, method=method)

    # ───────── 回调 ─────────
    def parse_notify(self, headers, body: bytes) -> PayResult:
        try:
            data = json.loads(body.decode("utf-8"))
        except ValueError:
            data = dict(urllib.parse.parse_qsl(body.decode("utf-8")))
        sig = data.get("sign")
        if not sig or not rsa.verify(self._pub, sign_string(data), sig, "SHA1"):
            raise SignatureError("盛付通回调签名不正确")
        if data.get("mchId") and str(data["mchId"]) != str(self.config["mch_id"]):
            raise SignatureError("商户号不匹配")
        return PayResult(order_no=data.get("outTradeNo", ""), status=STATUS.get(data.get("status", ""), "unknown"),
                         amount_cents=int(data.get("totalFee") or 0), trade_no=data.get("transactionId"), raw=data)

    def ack(self, ok: bool) -> tuple[int, str, str]:
        return (200, "SUCCESS" if ok else "FAIL", "text/plain")

    # ───────── 查单 / 关单 / 退款 ─────────
    def query(self, order: OrderInfo) -> PayResult:
        data = self._call("/pay/queryOrder", {"outTradeNo": order.order_no})
        if data.get("resultCode") not in (None, "SUCCESS"):
            if "NOT" in str(data.get("errorCode", "")).upper():
                return PayResult(order_no=order.order_no, status="pending")
            raise PaymentError(data.get("errorCodeDes") or "查单失败")
        return PayResult(order_no=order.order_no, status=STATUS.get(data.get("status", ""), "unknown"),
                         amount_cents=int(data.get("totalFee") or 0), trade_no=data.get("transactionId"), raw=data)

    def close(self, order: OrderInfo) -> None:
        try:
            self._call("/pay/closeOrder", {"outTradeNo": order.order_no})
        except PaymentError:
            pass

    def refund(self, order: OrderInfo, refund_no: str, amount_cents: int, reason: str) -> RefundResult:
        try:
            data = self._call("/refund/orderRefund", {"outTradeNo": order.order_no, "outRefundNo": refund_no,
                                                      "refundFee": amount_cents, "refundDesc": reason[:80] or "退款",
                                                      "notifyUrl": self.notify_url})
        except PaymentError as e:
            return RefundResult(ok=False, message=str(e))
        if data.get("resultCode") not in (None, "SUCCESS"):
            return RefundResult(ok=False, message=data.get("errorCodeDes") or data.get("errorCode"), raw=data)
        st = data.get("refundStatus") or data.get("status") or ""
        if st in ("REFUND_FAIL",):
            return RefundResult(ok=False, message="退款失败", raw=data)
        return RefundResult(ok=True, pending=st != "REFUND_SUCCESS", channel_refund_no=data.get("refundNo") or data.get("transactionId"),
                            raw=data)

    def query_refund(self, order: OrderInfo, refund_no: str) -> RefundResult:
        data = self._call("/refund/queryRefundOrder", {"outRefundNo": refund_no, "outTradeNo": order.order_no})
        st = data.get("refundStatus") or data.get("status") or ""
        return RefundResult(ok=st != "REFUND_FAIL", pending=st in ("REFUND_INIT", "REFUND_ING"), raw=data,
                            message="退款失败" if st == "REFUND_FAIL" else None)
