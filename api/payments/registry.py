from __future__ import annotations

from .base import PaymentChannel

CHANNEL_NAMES = {
    "alipay": "支付宝官方",
    "alipayVibe": "支付宝 vibe pay 次数包",
    "wechat": "微信支付官方",
    "wechatAppPay": "微信 App 支付",
    "shengpay": "盛付通",
    "lakalapay": "拉卡拉",
    "bank": "银行转账",
    "admin": "后台加款",
}


def channel_classes() -> dict[str, type[PaymentChannel]]:
    from .alipay import AlipayChannel
    from .alipay_vibe import AlipayVibeChannel
    from .lakala import LakalaChannel
    from .shengpay import ShengpayChannel
    from .wechat import WechatAppChannel, WechatChannel
    return {c.code: c for c in (AlipayChannel, AlipayVibeChannel, WechatChannel, WechatAppChannel, ShengpayChannel, LakalaChannel)}


def get_class(code: str) -> type[PaymentChannel]:
    classes = channel_classes()
    if code not in classes:
        raise KeyError(code)
    return classes[code]
