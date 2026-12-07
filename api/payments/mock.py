"""模拟支付：仅开发/测试环境（ENABLE_MOCK_PAY=1）可用，没有可用真实商户时兜底。"""
from __future__ import annotations

from ..core.config import get_settings
from .base import OrderInfo, PayAction, PaymentChannel, PayResult, RefundResult, Scene


class MockChannel(PaymentChannel):
    code = "mock"
    name = "模拟支付"
    METHODS = {"mock": "模拟支付"}

    def method_for(self, pay_type: str, scene: Scene) -> str | None:
        return "mock" if pay_type in ("alipay", "wechat") else None

    def create(self, order: OrderInfo, scene: Scene, method: str) -> PayAction:
        url = f"{get_settings().web_base_url}/pay/mock/{order.order_no}"
        return PayAction(type="mock", url=url, code=url, method="mock",
                         message="开发环境模拟支付：点击“模拟支付成功”即可完成")

    def parse_notify(self, headers, body) -> PayResult:
        raise NotImplementedError

    def query(self, order: OrderInfo) -> PayResult:
        return PayResult(order_no=order.order_no, status="pending")

    def refund(self, order: OrderInfo, refund_no: str, amount_cents: int, reason: str) -> RefundResult:
        return RefundResult(ok=True, channel_refund_no="MOCK" + refund_no)
