"""支付宝官方：当面付（扫码）、手机网站支付、电脑网站支付；查单、关单、退款。

签名：RSA2（SHA256withRSA），待签串为按 key 排序的 k=v&...（跳过 sign 与空值）。
接口响应验签：对 xxx_response 节点的原始 JSON 文本验签。
回调：application/x-www-form-urlencoded，验签时去掉 sign 和 sign_type；应答纯文本 success。
"""
from __future__ import annotations

import json
import urllib.parse
from datetime import datetime, timedelta

import httpx

from ..core.util import CN_TZ, to_cents
from . import rsa
from .base import OrderInfo, PayAction, PaymentChannel, PaymentError, PayResult, RefundResult, Scene, SignatureError

GATEWAY = "https://openapi.alipay.com/gateway.do"
SANDBOX_GATEWAY = "https://openapi-sandbox.dl.alipaydev.com/gateway.do"


class AlipayChannel(PaymentChannel):
    code = "alipay"
    name = "支付宝官方"
    METHODS = {"f2f": "当面付（扫码）", "wap": "手机网站支付", "page": "电脑网站支付"}
    CONFIG_FIELDS = [
        {"key": "app_id", "label": "APPID", "required": True},
        {"key": "app_private_key", "label": "应用私钥", "required": True, "secret": True, "type": "textarea"},
        {"key": "alipay_public_key", "label": "支付宝公钥", "required": True, "type": "textarea",
         "help": "开放平台“接口加签方式”里的支付宝公钥，不是应用公钥"},
        {"key": "seller_id", "label": "收款支付宝用户 ID（可选）"},
    ]

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.gateway = SANDBOX_GATEWAY if self.sandbox else GATEWAY
        self._pri = rsa.load_private(self.config.get("app_private_key", ""))
        self._pub = rsa.load_public(self.config.get("alipay_public_key", ""))
        self._http = httpx.Client(timeout=15)

    # ───────── 选择方式 ─────────
    def method_for(self, pay_type: str, scene: Scene) -> str | None:
        if pay_type != "alipay" or scene.kind in ("wechat", "app"):
            return None
        if scene.kind in ("alipay", "mobile"):
            for m in ("wap", "f2f"):
                if self.has(m):
                    return m
            return None
        for m in ("f2f", "page"):
            if self.has(m):
                return m
        return None

    # ───────── 签名 ─────────
    def _params(self, method: str, biz: dict, **extra) -> dict:
        p = {"app_id": self.config["app_id"], "method": method, "format": "JSON", "charset": "utf-8",
             "sign_type": "RSA2", "timestamp": datetime.now(CN_TZ).strftime("%Y-%m-%d %H:%M:%S"), "version": "1.0",
             "biz_content": json.dumps(biz, ensure_ascii=False, separators=(",", ":"))}
        p.update({k: v for k, v in extra.items() if v})
        p["sign"] = rsa.sign(self._pri, rsa.sorted_query(p), "SHA256")
        return p

    def _call(self, method: str, biz: dict, **extra) -> dict:
        params = self._params(method, biz, **extra)
        url = self.gateway + ("&charset=utf-8" if "?" in self.gateway else "?charset=utf-8")
        try:
            r = self._http.post(url, data=params)
        except httpx.HTTPError as e:
            raise PaymentError("支付宝接口暂时不可用") from e
        text = r.text
        node = method.replace(".", "_") + "_response"
        key = f'"{node}":'
        idx = text.find(key)
        if idx < 0:
            raise PaymentError("支付宝返回格式不正确")
        start = idx + len(key)
        while text[start] in " \t\r\n":
            start += 1
        resp, end = json.JSONDecoder().raw_decode(text, start)
        raw_node = text[start:end]
        full = json.loads(text)
        sig = full.get("sign")
        if sig and not self._verify_node(raw_node, sig, r.encoding):
            raise PaymentError("支付宝响应验签失败")
        return resp

    def _verify_node(self, raw_node: str, sig: str, encoding: str | None) -> bool:
        """按网关响应实际字符集验签（支付宝网关未指定或兼容旧接口时可能返回 GBK 字节流）。"""
        tried: list[str] = []
        for enc in (encoding or "utf-8", "utf-8", "gbk"):
            key = enc.lower()
            if key in tried:
                continue
            tried.append(key)
            try:
                raw_bytes = raw_node.encode(enc)
            except UnicodeEncodeError:
                continue
            if rsa.verify(self._pub, raw_bytes, sig, "SHA256"):
                return True
        return False

    @staticmethod
    def _expire(order: OrderInfo) -> str:
        if order.expire_at:
            at = order.expire_at.replace(tzinfo=None) + timedelta(hours=8)
            return at.strftime("%Y-%m-%d %H:%M:%S")
        return (datetime.now(CN_TZ) + timedelta(minutes=30)).strftime("%Y-%m-%d %H:%M:%S")

    # ───────── 下单 ─────────
    def create(self, order: OrderInfo, scene: Scene, method: str) -> PayAction:
        amount = f"{order.amount_cents / 100:.2f}"
        base = {"out_trade_no": order.order_no, "total_amount": amount, "subject": order.subject[:120],
                "time_expire": self._expire(order)}
        if method == "f2f":
            resp = self._call("alipay.trade.precreate", base, notify_url=self.notify_url)
            if resp.get("code") != "10000":
                raise PaymentError(f"支付宝下单失败：{resp.get('sub_msg') or resp.get('msg')}")
            qr = resp["qr_code"]
            return PayAction(type="qrcode", code=qr, method="f2f",
                             url="alipays://platformapi/startapp?saId=10000007&qrcode=" + urllib.parse.quote(qr, safe=""))
        if method == "wap":
            biz = {**base, "product_code": "QUICK_WAP_WAY", "quit_url": scene.return_url or ""}
            p = self._params("alipay.trade.wap.pay", biz, notify_url=self.notify_url, return_url=scene.return_url)
            return PayAction(type="redirect", url=self.gateway + "?" + urllib.parse.urlencode(p), method="wap")
        if method == "page":
            biz = {**base, "product_code": "FAST_INSTANT_TRADE_PAY", "qr_pay_mode": "2"}
            p = self._params("alipay.trade.page.pay", biz, notify_url=self.notify_url, return_url=scene.return_url)
            return PayAction(type="redirect", url=self.gateway + "?" + urllib.parse.urlencode(p), method="page")
        raise PaymentError("不支持的支付宝支付方式")

    # ───────── 回调 ─────────
    def parse_notify(self, headers, body: bytes) -> PayResult:
        form = dict(urllib.parse.parse_qsl(body.decode("utf-8"), keep_blank_values=True))
        sig = form.get("sign", "")
        if not sig or not rsa.verify(self._pub, rsa.sorted_query(form, skip=("sign", "sign_type")), sig, "SHA256"):
            raise SignatureError("支付宝回调签名不正确")
        if form.get("app_id") and form["app_id"] != self.config["app_id"]:
            raise SignatureError("APPID 不匹配")
        status = {"TRADE_SUCCESS": "paid", "TRADE_FINISHED": "paid", "WAIT_BUYER_PAY": "pending",
                  "TRADE_CLOSED": "closed"}.get(form.get("trade_status", ""), "unknown")
        return PayResult(order_no=form.get("out_trade_no", ""), status=status,
                         amount_cents=to_cents(form.get("total_amount") or "0"), trade_no=form.get("trade_no"), raw=form)

    # ───────── 查单 / 关单 / 退款 ─────────
    def query(self, order: OrderInfo) -> PayResult:
        resp = self._call("alipay.trade.query", {"out_trade_no": order.order_no})
        if resp.get("code") != "10000":
            if resp.get("sub_code") == "ACQ.TRADE_NOT_EXIST":
                return PayResult(order_no=order.order_no, status="pending")
            raise PaymentError(resp.get("sub_msg") or resp.get("msg") or "查单失败")
        status = {"TRADE_SUCCESS": "paid", "TRADE_FINISHED": "paid", "WAIT_BUYER_PAY": "pending",
                  "TRADE_CLOSED": "closed"}.get(resp.get("trade_status", ""), "unknown")
        return PayResult(order_no=order.order_no, status=status, amount_cents=to_cents(resp.get("total_amount") or "0"),
                         trade_no=resp.get("trade_no"), raw=resp)

    def close(self, order: OrderInfo) -> None:
        resp = self._call("alipay.trade.close", {"out_trade_no": order.order_no})
        if resp.get("code") != "10000" and resp.get("sub_code") not in ("ACQ.TRADE_NOT_EXIST", "ACQ.TRADE_STATUS_ERROR"):
            raise PaymentError(resp.get("sub_msg") or "关单失败")

    def refund(self, order: OrderInfo, refund_no: str, amount_cents: int, reason: str) -> RefundResult:
        resp = self._call("alipay.trade.refund", {"out_trade_no": order.order_no, "refund_amount": f"{amount_cents / 100:.2f}",
                                                  "refund_reason": reason[:100], "out_request_no": refund_no})
        if resp.get("code") == "10000":
            return RefundResult(ok=True, channel_refund_no=resp.get("trade_no"), raw=resp,
                                pending=resp.get("fund_change") != "Y")
        return RefundResult(ok=False, message=resp.get("sub_msg") or resp.get("msg"), raw=resp)
