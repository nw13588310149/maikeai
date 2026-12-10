"""支付宝 vibe pay（AI 收）次数包模式。

用户在支付宝里买的是商品某一档的「次数」，次数记在支付宝那边；应用确认买到之后按订单核销次数，再开通套餐。
接口都走支付宝开放平台网关，签名、验签和官方支付宝通道完全一样（RSA2），方法名前缀 alipay.aipay.nowpaydirect.：
  charge.query     查商品和档位（每档的价格、买一次给几次）
  purchase.create  给某个买家生成购买链接
  quota.query      查买家还剩几次
  quota.verify     核销次数
  quota.refresh    查核销结果
买家用 externalBuyerId 区分，填应用内的用户 ID。

本应用的处理（一个订单 = 买一次）：
  1. 下单：后台按套餐代号指定了档位就用它，否则按订单金额找同价的那一档；记下买家现在剩几次（baseline），
     生成购买链接。收银台电脑上显示二维码，手机上点按钮打开支付宝。
  2. 查单（收银台轮询、定时补查）：先按订单号查核销结果，核销过就算付了；没核销过就查剩余次数，
     比下单时多出了这一档给的次数，说明这次买到了，按订单号核销这么多次，核销成功才算支付成功、开通套餐。
  3. 核销用订单号做幂等号（outBizNo），重复查单不会多扣。
  没有支付回调；也不能原路退款，退款请到支付宝商家后台处理或退到余额。

接口文档没有公开，下面请求和返回的字段名是按开放平台的命名习惯写的，返回字段兼容几种常见写法。
拿到正式文档后对一下 P_* 和 F_* 这几组名字就行，流程不用动。
"""
from __future__ import annotations

import json
import logging
from decimal import Decimal, InvalidOperation
from typing import Any

from ..core.util import to_cents
from .alipay import AlipayChannel
from .base import OrderInfo, PayAction, PaymentError, PayResult, RefundResult, Scene, SignatureError

log = logging.getLogger("payments.vibe")

PREFIX = "alipay.aipay.nowpaydirect."
DEFAULT_PRODUCT_ID = "DIRECT_1d6b6dc2c4973641b5d080fc62d78a45"
METHOD = "alipay_vibe"
OK_CODE = "10000"

# ───────── 请求参数名 ─────────
P_PRODUCT = "outProductId"
P_BUYER = "externalBuyerId"
P_TIER = "chargeId"
P_COUNT = "quota"
P_BIZ_NO = "outBizNo"

# ───────── 返回字段名（按顺序取第一个有值的） ─────────
F_TIER_LIST = ("chargeList", "charges", "chargeInfos", "chargeInfoList", "tierList", "tiers", "skuList", "items", "list")
F_TIER_ID = ("chargeId", "outChargeId", "chargeCode", "tierId", "skuId", "id")
F_TIER_NAME = ("chargeName", "name", "title")
F_TIER_PRICE = ("price", "salePrice", "chargeAmount", "amount", "totalAmount")
F_TIER_COUNT = ("quota", "quotaCount", "chargeQuota", "count", "times", "totalQuota")
F_PURCHASE_URL = ("purchaseUrl", "purchaseLink", "payUrl", "buyUrl", "url", "link")
F_REMAINING = ("remainQuota", "remainingQuota", "availableQuota", "remainCount", "remaining", "leftQuota", "quota")
F_VERIFY_ID = ("verifyId", "verifyNo", "verifyOrderId", "verifyOrderNo", "orderId", "tradeNo")
F_VERIFY_STATUS = ("verifyStatus", "status", "state", "result")
VERIFY_DONE = {"SUCCESS", "SUCCEEDED", "SUCCEED", "DONE", "FINISHED", "FINISH", "VERIFIED", "TRUE"}
VERIFY_FAILED = {"FAIL", "FAILED", "FAILURE", "CLOSED", "REJECTED", "CANCELLED", "CANCELED", "FALSE"}


def _empty(v: Any) -> bool:
    return v is None or v == "" or v == [] or v == {}


def _pick(node: Any, keys: tuple[str, ...]) -> Any:
    """在这一层找；没有再往下一层的对象里找（有的接口把结果包在 data / result 里）。"""
    if not isinstance(node, dict):
        return None
    for k in keys:
        if not _empty(node.get(k)):
            return node[k]
    for v in node.values():
        if isinstance(v, dict):
            for k in keys:
                if not _empty(v.get(k)):
                    return v[k]
    return None


def _find_list(node: Any, keys: tuple[str, ...]) -> list[dict]:
    value = _pick(node, keys)
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            value = None
    return [x for x in value if isinstance(x, dict)] if isinstance(value, list) else []


def _int(v: Any, default: int = 0) -> int:
    try:
        return int(Decimal(str(v)))
    except (InvalidOperation, ValueError, TypeError):
        return default


class AlipayVibeChannel(AlipayChannel):
    code = "alipayVibe"
    name = "支付宝 vibe pay 次数包"
    METHODS = {METHOD: "次数包购买链接（扫码或打开支付宝）"}
    CONFIG_FIELDS = [
        *AlipayChannel.CONFIG_FIELDS[:3],
        {"key": "out_product_id", "label": "商品 ID（outProductId）", "help": f"不填就用 {DEFAULT_PRODUCT_ID}"},
        {"key": "tier_map", "label": "套餐和档位的对应（可选）", "type": "textarea",
         "help": 'JSON，按套餐代号指定档位和买一次给几次，比如 {"pro_30": {"charge_id": "档位ID", "count": 1}}。'
                 "不填就按订单金额找同价的档位，次数取档位自己的。"},
        {"key": "price_unit", "label": "档位价格的单位（可选）", "help": "填 yuan（元，默认）或 fen（分），和查档位接口返回的一致"},
    ]

    # ───────── 选择方式 ─────────
    def method_for(self, pay_type: str, scene: Scene) -> str | None:
        # 微信里打不开支付宝链接，App 内没有对接
        if pay_type != "alipay" or scene.kind in ("wechat", "app") or not self.has(METHOD):
            return None
        return METHOD

    @property
    def product_id(self) -> str:
        return str(self.config.get("out_product_id") or "").strip() or DEFAULT_PRODUCT_ID

    def _vcall(self, name: str, biz: dict, *, strict: bool = True) -> dict:
        resp = self._call(PREFIX + name, {P_PRODUCT: self.product_id, **biz})
        if strict and str(resp.get("code")) != OK_CODE:
            raise PaymentError(f"支付宝次数包接口出错：{resp.get('sub_msg') or resp.get('msg') or resp.get('code')}")
        return resp

    def _cents(self, v: Any) -> int:
        if _empty(v):
            return 0
        if str(self.config.get("price_unit") or "").strip().lower() == "fen":
            return _int(v)
        try:
            return to_cents(v)
        except (InvalidOperation, ValueError):
            return 0

    def _tier_map(self) -> dict:
        raw = self.config.get("tier_map")
        if isinstance(raw, dict):
            return raw
        text = str(raw or "").strip()
        if not text:
            return {}
        try:
            data = json.loads(text)
        except ValueError as e:
            raise PaymentError("后台填的「套餐和档位的对应」不是有效的 JSON") from e
        return data if isinstance(data, dict) else {}

    # ───────── 五个接口 ─────────
    def tiers(self) -> list[dict]:
        """charge.query：这个商品有哪些档位。"""
        out = []
        for row in _find_list(self._vcall("charge.query", {}), F_TIER_LIST):
            tier_id = _pick(row, F_TIER_ID)
            if _empty(tier_id):
                continue
            out.append({
                "id": str(tier_id),
                "name": str(_pick(row, F_TIER_NAME) or ""),
                "price_cents": self._cents(_pick(row, F_TIER_PRICE)),
                "count": max(1, _int(_pick(row, F_TIER_COUNT), 1)),
            })
        return out

    def remaining(self, buyer_id: str) -> int:
        """quota.query：买家还剩几次。"""
        return max(0, _int(_pick(self._vcall("quota.query", {P_BUYER: buyer_id}), F_REMAINING), 0))

    def purchase_url(self, buyer_id: str, tier_id: str) -> str:
        """purchase.create：这个买家买这一档的链接。"""
        url = _pick(self._vcall("purchase.create", {P_BUYER: buyer_id, P_TIER: tier_id}), F_PURCHASE_URL)
        if _empty(url):
            raise PaymentError("支付宝没有返回购买链接")
        return str(url)

    def verify(self, buyer_id: str, count: int, biz_no: str) -> str | None:
        """quota.verify：按订单号核销次数，返回核销单号（有的话）。"""
        resp = self._vcall("quota.verify", {P_BUYER: buyer_id, P_COUNT: count, P_BIZ_NO: biz_no})
        vid = _pick(resp, F_VERIFY_ID)
        return None if _empty(vid) else str(vid)

    def verify_result(self, buyer_id: str, biz_no: str) -> tuple[str, str | None]:
        """quota.refresh：这个订单号的核销结果。返回 (done / processing / none, 核销单号)。

        没核销过（接口报错或查不到）、核销失败都算 none，可以再核销一次。"""
        resp = self._vcall("quota.refresh", {P_BUYER: buyer_id, P_BIZ_NO: biz_no}, strict=False)
        if str(resp.get("code")) != OK_CODE:
            return "none", None
        vid = _pick(resp, F_VERIFY_ID)
        vid = None if _empty(vid) else str(vid)
        status = _pick(resp, F_VERIFY_STATUS)
        if isinstance(status, bool):
            return ("done" if status else "none"), vid
        text = str(status or "").strip().upper()
        if text in VERIFY_DONE:
            return "done", vid
        if not text or text in VERIFY_FAILED:
            return "none", vid
        return "processing", vid

    # ───────── 下单 ─────────
    def tier_for(self, order: OrderInfo) -> dict:
        mapped = self._tier_map().get(order.plan_code) if order.plan_code else None
        if isinstance(mapped, str):
            mapped = {"charge_id": mapped}
        if isinstance(mapped, dict):
            tier_id = str(mapped.get("charge_id") or mapped.get("chargeId") or "").strip()
            if tier_id:
                return {"id": tier_id, "count": max(1, _int(mapped.get("count"), 1))}
        same = [t for t in self.tiers() if t["price_cents"] == order.amount_cents]
        if len(same) == 1:
            return same[0]
        if not same:
            raise PaymentError("支付宝次数包里没有和这个套餐同价的档位，请在后台填「套餐和档位的对应」")
        raise PaymentError("支付宝次数包里有好几个同价的档位，请在后台指定这个套餐用哪一档")

    def create(self, order: OrderInfo, scene: Scene, method: str) -> PayAction:
        buyer = order.buyer_id
        if not buyer:
            raise PaymentError("订单缺少买家，不能用次数包支付")
        tier = self.tier_for(order)
        # 先记下现在剩几次：之后多出这一档的次数，才算这一单买到了
        baseline = self.remaining(buyer)
        url = self.purchase_url(buyer, tier["id"])
        vibe = {"charge_id": tier["id"], "count": tier["count"], "baseline": baseline}
        return PayAction(type="qrcode", code=url, url=url, method=METHOD, info={"vibe": vibe})

    # ───────── 查单 ─────────
    def _paid(self, order: OrderInfo, verify_id: str | None) -> PayResult:
        # 次数包没有金额回传：核销成功就按订单金额入账
        return PayResult(order_no=order.order_no, status="paid", amount_cents=order.amount_cents,
                         trade_no=verify_id or f"VIBE{order.order_no}", raw={"verify_id": verify_id})

    def query(self, order: OrderInfo) -> PayResult:
        pending = PayResult(order_no=order.order_no, status="pending")
        vibe = (order.action_info or {}).get("vibe") or {}
        buyer = order.buyer_id
        if not vibe or not buyer:
            return pending
        status, vid = self.verify_result(buyer, order.order_no)
        if status == "done":
            return self._paid(order, vid)
        if status == "processing":
            return pending
        count = max(1, _int(vibe.get("count"), 1))
        if self.remaining(buyer) - _int(vibe.get("baseline"), 0) < count:
            return pending
        vid = self.verify(buyer, count, order.order_no) or vid
        status, rid = self.verify_result(buyer, order.order_no)
        if status == "done":
            return self._paid(order, rid or vid)
        log.info("次数包核销已提交，结果还没出来 order=%s status=%s", order.order_no, status)
        return pending

    # ───────── 回调 / 关单 / 退款 ─────────
    def parse_notify(self, headers, body: bytes) -> PayResult:
        raise SignatureError("次数包不走支付回调，到账靠查单")

    def close(self, order: OrderInfo) -> None:
        # 购买链接关不掉；用户之后再买，次数留在他的账户里，下一单会用上
        return None

    def refund(self, order: OrderInfo, refund_no: str, amount_cents: int, reason: str) -> RefundResult:
        return RefundResult(ok=False, message="次数包订单不能原路退款，请到支付宝商家后台处理，或者选择退到余额")
