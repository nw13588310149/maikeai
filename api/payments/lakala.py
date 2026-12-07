"""拉卡拉开放平台 v3。

  alipay_qr  聚合主扫 /api/v3/labs/trans/preorder trans_type=41（支付宝扫码；手机上可直接拉起支付宝）
  wx_jsapi   聚合主扫 trans_type=51（微信内，需要公众号 openid；拉卡拉不支持微信 NATIVE）
  counter    聚合收银台 /api/v3/ccss/counter/order/special_create（微信；返回收银台地址，手机浏览器/电脑都能付）

请求头 Authorization: LKLAPI-SHA256withRSA appid,serial_no,timestamp,nonce_str,signature，
待签串 appid\\nserial_no\\ntimestamp\\nnonce_str\\nbody\\n。
应答头 Lklapi-*、回调头 Authorization（timestamp,nonce_str,signature），待签串 [appid\\nserial\\n]timestamp\\nnonce\\nbody\\n，
用拉卡拉平台证书验签。回调应答 {"code":"SUCCESS","message":"执行成功"}。
"""
from __future__ import annotations

import json
import re
import time
import urllib.parse
from datetime import datetime, timedelta

import httpx

from ..core.crypto import random_code
from ..core.util import CN_TZ
from . import rsa
from .base import OrderInfo, PayAction, PaymentChannel, PaymentError, PayResult, RefundResult, Scene, SignatureError

PROD = "https://s2.lakala.com"
TEST = "https://test.wsmsd.cn/sit"

TRADE_STATUS = {"SUCCESS": "paid", "PART_REFUND": "paid", "REFUND": "paid", "INIT": "pending", "CREATE": "pending",
                "DEAL": "pending", "UNKNOWN": "pending", "FAIL": "closed", "CLOSE": "closed", "REVOKED": "closed"}
COUNTER_STATUS = {"0": "pending", "1": "pending", "2": "paid", "3": "closed", "4": "closed", "5": "closed", "6": "paid"}


def parse_auth(value: str) -> dict[str, str]:
    return dict(re.findall(r'(\w+)="([^"]*)"', value or ""))


class LakalaChannel(PaymentChannel):
    code = "lakalapay"
    name = "拉卡拉"
    METHODS = {"alipay_qr": "支付宝扫码（主扫 41）", "wx_jsapi": "微信公众号（主扫 51）", "counter": "聚合收银台"}
    CONFIG_FIELDS = [
        {"key": "appid", "label": "开放平台 APPID", "required": True},
        {"key": "serial_no", "label": "商户证书序列号", "required": True},
        {"key": "merchant_no", "label": "商户号", "required": True},
        {"key": "term_no", "label": "终端号", "required": True},
        {"key": "private_key", "label": "商户私钥", "required": True, "secret": True, "type": "textarea"},
        {"key": "platform_cert", "label": "拉卡拉平台证书（lkl-apigw）", "required": True, "type": "textarea"},
        {"key": "wx_appid", "label": "微信公众号 AppID（sub_appid）", "help": "微信内支付使用，需在拉卡拉报备"},
        {"key": "wx_secret", "label": "微信公众号 AppSecret", "secret": True},
    ]

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.base = TEST if self.sandbox else PROD
        self._pri = rsa.load_private(self.config.get("private_key", ""))
        self._pub = rsa.load_public(self.config.get("platform_cert", ""))
        self._http = httpx.Client(base_url=self.base, timeout=15)

    def method_for(self, pay_type: str, scene: Scene) -> str | None:
        if scene.kind == "app":
            return None
        if pay_type == "alipay":
            if scene.kind == "wechat":
                return None
            order = ("alipay_qr",)
        elif pay_type == "wechat":
            if scene.kind == "alipay":
                return None
            if scene.kind == "wechat" and self.config.get("wx_appid") and (scene.openid or self.config.get("wx_secret")):
                order = ("wx_jsapi", "counter")
            else:
                order = ("counter",)
        else:
            return None
        return next((m for m in order if self.has(m)), None)

    # ───────── 通讯 ─────────
    def _authorization(self, body: str) -> str:
        appid, serial = self.config["appid"], self.config["serial_no"]
        ts, nonce = str(int(time.time())), random_code(12)
        sig = rsa.sign(self._pri, f"{appid}\n{serial}\n{ts}\n{nonce}\n{body}\n")
        return f'LKLAPI-SHA256withRSA appid="{appid}",serial_no="{serial}",timestamp="{ts}",nonce_str="{nonce}",signature="{sig}"'

    def _call(self, path: str, req_data: dict, ok_codes=("BBS00000", "000000")) -> dict:
        payload = {"req_time": datetime.now(CN_TZ).strftime("%Y%m%d%H%M%S"), "version": "3.0",
                   "req_data": {k: v for k, v in req_data.items() if v is not None and v != ""}}
        body = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        try:
            r = self._http.post(path, content=body.encode(), headers={
                "Authorization": self._authorization(body), "Content-Type": "application/json", "Accept": "application/json"})
        except httpx.HTTPError as e:
            raise PaymentError("拉卡拉接口暂时不可用") from e
        text = r.text
        h = {k.lower(): v for k, v in r.headers.items()}
        if h.get("lklapi-signature"):
            msg = f"{h.get('lklapi-appid', '')}\n{h.get('lklapi-serial', '')}\n{h.get('lklapi-timestamp', '')}\n" \
                  f"{h.get('lklapi-nonce', '')}\n{text}\n"
            if not rsa.verify(self._pub, msg, h["lklapi-signature"]):
                raise PaymentError("拉卡拉应答验签失败")
        try:
            data = json.loads(text)
        except ValueError as e:
            raise PaymentError(f"拉卡拉返回异常（HTTP {r.status_code}）") from e
        if str(data.get("code")) not in ok_codes:
            raise PaymentError(f"拉卡拉：{data.get('msg') or data.get('code')}", )
        return data.get("resp_data") or {}

    def _location(self, ip: str | None) -> dict:
        return {"request_ip": ip or "127.0.0.1"}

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
        c = self.config
        if method == "counter":
            data = self._call("/api/v3/ccss/counter/order/special_create", {
                "out_order_no": order.order_no, "merchant_no": c["merchant_no"], "total_amount": order.amount_cents,
                "order_efficient_time": self._expire(order), "notify_url": self.notify_url, "support_refund": 1,
                "callback_url": scene.return_url, "order_info": order.subject[:60],
                "counter_param": json.dumps({"pay_mode": "WECHAT"})})
            url = data.get("counter_url")
            if not url:
                raise PaymentError("拉卡拉未返回收银台地址")
            return PayAction(type="redirect", url=url, method="counter")
        common = {"merchant_no": c["merchant_no"], "term_no": c["term_no"], "out_trade_no": order.order_no,
                  "total_amount": str(order.amount_cents), "location_info": self._location(scene.client_ip),
                  "subject": order.subject[:40], "notify_url": self.notify_url}
        if method == "alipay_qr":
            data = self._call("/api/v3/labs/trans/preorder", {**common, "account_type": "ALIPAY", "trans_type": "41",
                                                              "acc_busi_fields": {"timeout_express": "15"}})
            code = (data.get("acc_resp_fields") or {}).get("code")
            if not code:
                raise PaymentError("拉卡拉未返回二维码")
            return PayAction(type="qrcode", code=code, method=method,
                             url="alipays://platformapi/startapp?saId=10000007&qrcode=" + urllib.parse.quote(code, safe=""))
        if method == "wx_jsapi":
            if not scene.openid:
                return PayAction(type="redirect", url=self.oauth_url(order.order_no, scene.return_url), method="jsapi_oauth")
            data = self._call("/api/v3/labs/trans/preorder", {
                **common, "account_type": "WECHAT", "trans_type": "51",
                "acc_busi_fields": {"sub_appid": c.get("wx_appid"), "user_id": scene.openid}})
            f = data.get("acc_resp_fields") or {}
            params = {"appId": f.get("app_id"), "timeStamp": f.get("time_stamp"), "nonceStr": f.get("nonce_str"),
                      "package": f.get("package"), "signType": f.get("sign_type"), "paySign": f.get("pay_sign")}
            if not params["package"]:
                raise PaymentError("拉卡拉未返回微信支付参数")
            return PayAction(type="jsapi", params=params, method=method)
        raise PaymentError("不支持的拉卡拉支付方式")

    # ───────── 回调 ─────────
    def parse_notify(self, headers, body: bytes) -> PayResult:
        h = {k.lower(): v for k, v in dict(headers).items()}
        auth = parse_auth(h.get("authorization", ""))
        text = body.decode("utf-8")
        ts, nonce, sig = auth.get("timestamp"), auth.get("nonce_str"), auth.get("signature")
        if not (ts and nonce and sig) or not rsa.verify(self._pub, f"{ts}\n{nonce}\n{text}\n", sig):
            raise SignatureError("拉卡拉回调签名不正确")
        data = json.loads(text)
        if "order_status" in data:
            trade = data.get("order_trade_info") or {}
            if isinstance(trade, list):
                trade = next((t for t in trade if t.get("trade_type") == "PAY"), trade[0] if trade else {})
            return PayResult(order_no=data.get("out_order_no", ""), status=COUNTER_STATUS.get(str(data["order_status"]), "unknown"),
                             amount_cents=int(trade.get("trade_amount") or data.get("total_amount") or 0),
                             trade_no=trade.get("trade_no") or data.get("pay_order_no"), raw=data)
        st = data.get("trade_status") or data.get("trade_state") or ""
        return PayResult(order_no=data.get("out_trade_no", ""), status=TRADE_STATUS.get(st, "unknown"),
                         amount_cents=int(data.get("total_amount") or 0), trade_no=data.get("trade_no"), raw=data)

    def ack(self, ok: bool) -> tuple[int, str, str]:
        body = {"code": "SUCCESS", "message": "执行成功"} if ok else {"code": "FAIL", "message": "失败"}
        return (200, json.dumps(body, ensure_ascii=False), "application/json")

    # ───────── 查单 / 关单 / 退款 ─────────
    def query(self, order: OrderInfo) -> PayResult:
        c = self.config
        if order.method == "counter":
            data = self._call("/api/v3/ccss/counter/order/query", {"out_order_no": order.order_no,
                                                                   "merchant_no": c["merchant_no"]})
            trades = data.get("order_trade_info_list") or data.get("order_trade_info") or []
            if isinstance(trades, dict):
                trades = [trades]
            pay = next((t for t in trades if t.get("trade_type") == "PAY" and t.get("trade_status") == "S"), {})
            return PayResult(order_no=order.order_no, status=COUNTER_STATUS.get(str(data.get("order_status")), "unknown"),
                             amount_cents=int(pay.get("trade_amount") or data.get("total_amount") or 0),
                             trade_no=pay.get("trade_no") or data.get("pay_order_no"), raw=data)
        data = self._call("/api/v3/labs/query/tradequery", {"merchant_no": c["merchant_no"], "term_no": c["term_no"],
                                                            "out_trade_no": order.order_no})
        return PayResult(order_no=order.order_no, status=TRADE_STATUS.get(data.get("trade_state", ""), "unknown"),
                         amount_cents=int(data.get("total_amount") or 0), trade_no=data.get("trade_no"), raw=data)

    def close(self, order: OrderInfo) -> None:
        c = self.config
        try:
            if order.method == "counter":
                self._call("/api/v3/ccss/counter/order/close", {"out_order_no": order.order_no,
                                                                "merchant_no": c["merchant_no"]})
            else:
                self._call("/api/v3/labs/relation/close", {"merchant_no": c["merchant_no"], "term_no": c["term_no"],
                                                           "origin_out_trade_no": order.order_no,
                                                           "location_info": self._location(None)})
        except PaymentError:
            pass

    def refund(self, order: OrderInfo, refund_no: str, amount_cents: int, reason: str) -> RefundResult:
        c = self.config
        req = {"merchant_no": c["merchant_no"], "term_no": c["term_no"], "out_trade_no": refund_no,
               "refund_amount": str(amount_cents), "refund_reason": reason[:60] or "退款",
               "location_info": self._location(None)}
        if order.trade_no:
            req["origin_trade_no"] = order.trade_no
        else:
            req["origin_out_trade_no"] = order.order_no
        try:
            data = self._call("/api/v3/labs/relation/refund", req)
        except PaymentError as e:
            return RefundResult(ok=False, message=str(e))
        st = data.get("trade_state") or ""
        if st == "FAIL":
            return RefundResult(ok=False, message=data.get("trade_state_desc") or "退款失败", raw=data)
        return RefundResult(ok=True, pending=st not in ("SUCCESS",), channel_refund_no=data.get("trade_no"), raw=data)
