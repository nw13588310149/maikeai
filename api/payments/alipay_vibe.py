"""支付宝 vibe pay（即刻收直连模式）次数包通道。

用户在支付宝里买的是直连商品某一档的「次数」，次数记在支付宝那边；应用确认买到之后按订单核销次数，再开通套餐。
接口走支付宝开放平台网关（RSA2 签名/验签与官方支付宝通道一致），biz_content 采用 snake_case 命名，
方法名前缀 alipay.aipay.nowpaydirect.：
  charge.query     查商品收费状态（capability_status）及可售档位（charging_options: sku_id/display_name/price）
  purchase.create  为 external_buyer_id 生成购买链接（purchase_url）和扫码地址（purchase_qr_code）
  quota.query      查买家剩余可用次数（remaining）
  quota.verify     按 out_request_no 幂等核销指定次数（amount），返回 consume_status（SUCCEEDED/PROCESSING/FAILED）
  quota.refresh    按原 out_request_no 查核销最终状态，不产生新扣减

业务流程（一个订单 = 买一次）：
  1. 下单：后台按套餐代号指定了档位就用它，否则调 charge.query 校验 capability_status == ENABLED 并按订单金额匹配同价档位；
     先查买家当前剩余次数（baseline），再调 purchase.create 生成购买二维码（purchase_qr_code）和手机唤起链接（purchase_url）。
  2. 查单（收银台 3 秒轮询、手动刷新、worker 定时补查）：
     a) 先按订单号调 quota.refresh：SUCCEEDED 直接入账，PROCESSING 等待下次查证，绝不换号重扣；
     b) 未核销则调 quota.query：remaining - baseline >= count 说明本次购买已到账；
     c) 调 quota.verify（out_request_no = order_no，amount = count）：SUCCEEDED 直接入账开通套餐，PROCESSING 等下次轮询刷新。
  没有异步支付回调；也不支持原路退款，退款请到支付宝商家后台处理或退到余额。
"""
from __future__ import annotations

import json
import logging
from decimal import Decimal, InvalidOperation
from typing import Any

from ..core.util import to_cents, yuan
from .alipay import AlipayChannel
from .base import OrderInfo, PayAction, PaymentError, PayResult, RefundResult, Scene, SignatureError

log = logging.getLogger("payments.vibe")

PREFIX = "alipay.aipay.nowpaydirect."
DEFAULT_PRODUCT_ID = "DIRECT_1d6b6dc2c4973641b5d080fc62d78a45"
METHOD = "alipay_vibe"
OK_CODE = "10000"

# ───────── 请求参数名（支付宝 OpenAPI biz_content 规范：snake_case） ─────────
P_PRODUCT = "out_product_id"
P_BUYER = "external_buyer_id"
P_SKU = "sku_id"
P_REQUEST_NO = "out_request_no"
P_AMOUNT = "amount"
P_REASON = "consume_reason"
P_CALLBACK_URL = "callback_url"

# ───────── 返回字段名（官方 snake_case 优先，兼容常见别名） ─────────
F_CAPABILITY_STATUS = ("capability_status", "capabilityStatus")
F_BILLING_MODE = ("billing_mode", "billingMode", "charge_mode", "chargeMode")
F_QUOTA_UNIT = ("quota_unit", "quotaUnit")
F_TIER_LIST = ("charging_options", "chargingOptions", "skus", "charge_list", "chargeList", "charges", "items", "list")
F_TIER_ID = ("sku_id", "skuId", "charge_id", "chargeId", "out_charge_id", "id")
F_TIER_NAME = ("display_name", "displayName", "charge_name", "chargeName", "name", "title")
F_TIER_PRICE = ("price", "sale_price", "salePrice", "charge_amount", "amount", "total_amount")
F_TIER_COUNT = ("quota", "quota_amount", "quotaAmount", "quota_count", "quantity", "count", "times", "total_quota")
F_PURCHASE_URL = ("purchase_url", "purchaseUrl", "purchase_link", "purchaseLink", "pay_url", "payUrl", "url")
F_PURCHASE_QR = ("purchase_qr_code", "purchaseQrCode", "qr_code", "qrCode")
F_REMAINING = ("remaining", "remain_quota", "remainQuota", "remaining_quota", "available_quota", "remain_count", "left_quota", "quota")
F_VERIFY_ID = ("verify_id", "verifyId", "verify_no", "verifyNo", "consume_id", "out_request_no", "outRequestNo", "trade_no")
F_VERIFY_STATUS = ("consume_status", "consumeStatus", "verify_status", "verifyStatus", "status", "state")

VERIFY_DONE = {"SUCCEEDED", "SUCCESS", "SUCCEED", "DONE", "FINISHED", "FINISH", "VERIFIED", "TRUE"}
VERIFY_PROCESSING = {"PROCESSING", "PENDING", "IN_PROGRESS", "WAIT"}
VERIFY_FAILED = {"FAILED", "FAIL", "FAILURE", "CLOSED", "REJECTED", "CANCELLED", "CANCELED", "FALSE"}

CAPABILITY_TIPS = {
    "NOT_CONFIGURED": "尚未配置收费档位",
    "CONFIGURING": "正在配置中",
    "PENDING": "正在审核中",
    "ACTION_REQUIRED": "需要处理审核或配置问题",
    "DISABLED": "已下架或停用",
}


def _empty(v: Any) -> bool:
    return v is None or v == "" or v == [] or v == {}


def _pick(node: Any, keys: tuple[str, ...]) -> Any:
    """在这一层找；没有再往下一层的对象里找（兼容包在 data / result 里的响应）。"""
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


def _parse_consume_status(resp: dict, *, default_done: bool = False) -> tuple[str, str | None]:
    """解析 quota.verify / quota.refresh 的核销状态，返回 (done / processing / none, 流水号)。"""
    vid = _pick(resp, F_VERIFY_ID)
    vid = None if _empty(vid) else str(vid)
    status = _pick(resp, F_VERIFY_STATUS)
    if isinstance(status, bool):
        return ("done" if status else "none"), vid
    text = str(status or "").strip().upper()
    if text in VERIFY_DONE:
        return "done", vid
    if text in VERIFY_PROCESSING:
        return "processing", vid
    if text in VERIFY_FAILED:
        return "none", vid
    if not text:
        return ("done" if default_done else "none"), vid
    return "processing", vid


class AlipayVibeChannel(AlipayChannel):
    code = "alipayVibe"
    name = "支付宝 vibe pay 次数包"
    METHODS = {METHOD: "次数包购买链接（扫码或打开支付宝）"}
    CONFIG_FIELDS = [
        *AlipayChannel.CONFIG_FIELDS[:3],
        {"key": "out_product_id", "label": "商品 ID（outProductId）", "help": f"不填默认使用 {DEFAULT_PRODUCT_ID}"},
        {"key": "tier_map", "label": "套餐和档位的对应（可选）", "type": "textarea",
         "help": 'JSON，按套餐代号指定档位 SKU 和核销次数，如 {"starter_30": {"sku_id": "档位SKU_ID", "count": 1}}。'
                 "不填时自动按订单金额匹配同价档位，次数默认为 1。点列表里的「测试连接」可查看商品当前所有档位和 SKU ID。"},
        {"key": "price_unit", "label": "档位价格单位（可选）", "help": "默认 yuan（元，即刻收官方标准），如返回分为单位填 fen"},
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
    def charge_info(self) -> dict:
        """charge.query：查询直连商品收费状态、计费模式及档位列表。"""
        resp = self._vcall("charge.query", {})
        status = str(_pick(resp, F_CAPABILITY_STATUS) or "").strip().upper()
        tiers = []
        for row in _find_list(resp, F_TIER_LIST):
            tier_id = _pick(row, F_TIER_ID)
            if _empty(tier_id):
                continue
            tiers.append({
                "id": str(tier_id),
                "name": str(_pick(row, F_TIER_NAME) or ""),
                "price_cents": self._cents(_pick(row, F_TIER_PRICE)),
                "count": max(1, _int(_pick(row, F_TIER_COUNT), 1)),
            })
        return {
            "capability_status": status,
            "billing_mode": str(_pick(resp, F_BILLING_MODE) or "").strip().upper(),
            "quota_unit": str(_pick(resp, F_QUOTA_UNIT) or "").strip().upper(),
            "tiers": tiers,
        }

    def tiers(self) -> list[dict]:
        """charge.query：校验商品允许购买并返回档位列表。"""
        info = self.charge_info()
        status = info["capability_status"]
        if status and status != "ENABLED":
            tip = CAPABILITY_TIPS.get(status, status)
            raise PaymentError(f"支付宝次数包商品暂不可购买（{tip}），请在支付宝即刻收管理小程序检查")
        return info["tiers"]

    def remaining(self, buyer_id: str) -> int:
        """quota.query：查询买家剩余可用次数。"""
        return max(0, _int(_pick(self._vcall("quota.query", {P_BUYER: buyer_id}), F_REMAINING), 0))

    def purchase_links(
        self,
        buyer_id: str,
        *,
        out_request_no: str,
        sku_id: str = "",
        callback_url: str = "",
    ) -> tuple[str, str]:
        """purchase.create：为买家创建购买入口，返回 (purchase_qr_code, purchase_url)。"""
        biz: dict[str, Any] = {P_REQUEST_NO: out_request_no, P_BUYER: buyer_id}
        if sku_id:
            biz[P_SKU] = sku_id
        if callback_url and callback_url.startswith("https://"):
            biz[P_CALLBACK_URL] = callback_url
        resp = self._vcall("purchase.create", biz)
        qr = _pick(resp, F_PURCHASE_QR)
        url = _pick(resp, F_PURCHASE_URL)
        qr_str = "" if _empty(qr) else str(qr)
        url_str = "" if _empty(url) else str(url)
        if not qr_str and not url_str:
            raise PaymentError("支付宝没有返回购买链接")
        return qr_str, url_str

    def verify(self, buyer_id: str, count: int, biz_no: str, *, reason: str = "") -> tuple[str, str | None]:
        """quota.verify：按 out_request_no 幂等核销次数，返回 (done / processing / none, 流水号)。"""
        biz: dict[str, Any] = {
            P_BUYER: buyer_id,
            P_REQUEST_NO: biz_no,
            P_AMOUNT: max(1, int(count)),
            P_REASON: (reason or f"订单 {biz_no}")[:256],
        }
        resp = self._vcall("quota.verify", biz)
        return _parse_consume_status(resp, default_done=True)

    def verify_result(self, buyer_id: str, biz_no: str) -> tuple[str, str | None]:
        """quota.refresh：按原 out_request_no 查核销结果，返回 (done / processing / none, 流水号)。

        没核销过（接口报错或查不到）、核销失败都算 none，可以再核销一次。
        """
        resp = self._vcall("quota.refresh", {P_BUYER: buyer_id, P_REQUEST_NO: biz_no}, strict=False)
        if str(resp.get("code")) != OK_CODE:
            return "none", None
        return _parse_consume_status(resp, default_done=False)

    # ───────── 后台连通性测试 ─────────
    def test_connection(self) -> tuple[bool, str]:
        info = self.charge_info()
        status = info["capability_status"]
        if status and status != "ENABLED":
            tip = CAPABILITY_TIPS.get(status, status)
            return False, f"网关连接正常，但商品 {self.product_id} 当前不可售（{tip}），请到即刻收管理小程序处理"
        tiers = info["tiers"]
        if not tiers:
            return True, f"连接正常（商品 {self.product_id} 已启用，但还没有查到可售档位）"
        summary = "；".join(
            f"{t['name'] or '未命名'} ¥{yuan(t['price_cents'])} [{t['id']}]" for t in tiers[:6]
        )
        more = f" 等共 {len(tiers)} 档" if len(tiers) > 6 else ""
        return True, f"连接正常（商品已启用，档位：{summary}{more}）"

    # ───────── 下单 ─────────
    def tier_for(self, order: OrderInfo) -> dict:
        mapped = self._tier_map().get(order.plan_code) if order.plan_code else None
        if isinstance(mapped, str):
            mapped = {"sku_id": mapped}
        if isinstance(mapped, dict):
            tier_id = str(mapped.get("sku_id") or mapped.get("skuId") or mapped.get("charge_id") or mapped.get("chargeId") or "").strip()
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
        qr_code, purchase_url = self.purchase_links(
            buyer,
            out_request_no=f"buy_{order.order_no}",
            sku_id=tier["id"],
            callback_url=scene.return_url,
        )
        vibe = {"sku_id": tier["id"], "charge_id": tier["id"], "count": tier["count"], "baseline": baseline}
        return PayAction(
            type="qrcode",
            code=qr_code or purchase_url,
            url=purchase_url or qr_code,
            method=METHOD,
            info={"vibe": vibe},
        )

    # ───────── 查单与核销 ─────────
    def _paid(self, order: OrderInfo, verify_id: str | None) -> PayResult:
        # 次数包没有金额回传：核销成功就按订单金额入账
        return PayResult(
            order_no=order.order_no,
            status="paid",
            amount_cents=order.amount_cents,
            trade_no=verify_id or f"VIBE{order.order_no}",
            raw={"verify_id": verify_id},
        )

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
        v_status, v_id = self.verify(buyer, count, order.order_no, reason=order.subject)
        if v_status == "done":
            return self._paid(order, v_id or vid)
        if v_status == "processing":
            log.info("次数包核销处理中，等待后续刷新确认 order=%s", order.order_no)
            return pending
        log.warning("次数包核销未成功 order=%s status=%s", order.order_no, v_status)
        return pending

    # ───────── 回调 / 关单 / 退款 ─────────
    def parse_notify(self, headers, body: bytes) -> PayResult:
        raise SignatureError("次数包不走支付回调，到账靠查单")

    def close(self, order: OrderInfo) -> None:
        # 购买链接关不掉；用户之后再买，次数留在他的账户里
        return None

    def refund(self, order: OrderInfo, refund_no: str, amount_cents: int, reason: str) -> RefundResult:
        return RefundResult(ok=False, message="次数包订单不能原路退款，请到支付宝商家后台处理，或者选择退到余额")
