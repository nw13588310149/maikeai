"""支付渠道统一接口。

每个渠道类声明：
  - code / name
  - CONFIG_FIELDS：后台“支付商户”表单字段（secret=True 的只加密保存、不回显）
  - METHODS：已实现的支付方式；method_for(pay_type, scene) 决定在当前环境下用哪种
实例化时传入单个商户的参数，所以同一渠道可以配多个商户。
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import asdict, dataclass, field
from typing import Any, ClassVar


class PaymentError(Exception):
    """渠道下单/查单/退款失败，message 可以直接给用户看。"""


class SignatureError(PaymentError):
    """回调验签失败。"""


@dataclass
class Scene:
    """支付环境。kind: wechat（微信内）/ alipay（支付宝内）/ mobile（手机浏览器）/ desktop / app"""
    kind: str
    client_ip: str = ""
    openid: str | None = None
    return_url: str = ""
    os: str = ""


@dataclass
class PayAction:
    """前端拿到后怎么做：
    qrcode   展示二维码（code 为二维码内容）
    redirect 跳转 url（手机网站支付、H5、收银台）
    form     自动提交 html 表单（电脑网站支付）
    jsapi    微信内调起支付（params 给 WeixinJSBridge）
    app      原生 App 调起（params）
    offline  线下转账（info 展示收款信息）
    manual_qr 个人收款码（code 为收款码内容，method 为 wechat / alipay，info 带金额和备注码），人工核对
    guide    当前环境不能用，提示换环境（message）
    mock     开发环境模拟支付
    """
    type: str
    code: str | None = None
    url: str | None = None
    html: str | None = None
    params: dict | None = None
    info: dict | None = None
    message: str | None = None
    method: str | None = None

    def to_dict(self) -> dict:
        return {k: v for k, v in asdict(self).items() if v is not None}


@dataclass
class PayResult:
    order_no: str
    status: str                      # paid / pending / closed / refunded / unknown
    amount_cents: int = 0
    trade_no: str | None = None
    raw: dict = field(default_factory=dict)

    @property
    def paid(self) -> bool:
        return self.status == "paid"


@dataclass
class RefundResult:
    ok: bool
    pending: bool = False
    channel_refund_no: str | None = None
    message: str | None = None
    raw: dict = field(default_factory=dict)


@dataclass
class OrderInfo:
    """渠道需要的订单信息（与 ORM 解耦，方便测试）。"""
    order_no: str
    amount_cents: int
    subject: str
    created_at: Any = None
    expire_at: Any = None
    trade_no: str | None = None
    paid_cents: int = 0
    method: str | None = None
    # 买家（应用内用户 ID）、套餐代号、下单时渠道记下的东西（pay_action.info）：次数包渠道要用
    buyer_id: str = ""
    plan_code: str = ""
    action_info: dict = field(default_factory=dict)


class PaymentChannel(ABC):
    code: ClassVar[str]
    name: ClassVar[str]
    CONFIG_FIELDS: ClassVar[list[dict]] = []
    METHODS: ClassVar[dict[str, str]] = {}

    def __init__(self, merchant_id: int, config: dict, *, sandbox: bool = False, notify_url: str = "",
                 enabled_methods: list[str] | None = None):
        self.merchant_id = merchant_id
        self.config = config
        self.sandbox = sandbox
        self.notify_url = notify_url
        self.enabled_methods = [m for m in (enabled_methods or list(self.METHODS)) if m in self.METHODS]

    def has(self, method: str) -> bool:
        return method in self.enabled_methods

    @abstractmethod
    def method_for(self, pay_type: str, scene: Scene) -> str | None:
        """pay_type: alipay / wechat。返回本渠道在该环境用的方式，不支持返回 None。"""

    @abstractmethod
    def create(self, order: OrderInfo, scene: Scene, method: str) -> PayAction:
        raise NotImplementedError

    @abstractmethod
    def parse_notify(self, headers: dict[str, str], body: bytes) -> PayResult:
        """验签失败抛 SignatureError。"""

    def ack(self, ok: bool) -> tuple[int, str, str]:
        return (200, "success" if ok else "fail", "text/plain")

    @abstractmethod
    def query(self, order: OrderInfo) -> PayResult:
        raise NotImplementedError

    def close(self, order: OrderInfo) -> None:
        return None

    @abstractmethod
    def refund(self, order: OrderInfo, refund_no: str, amount_cents: int, reason: str) -> RefundResult:
        raise NotImplementedError

    def query_refund(self, order: OrderInfo, refund_no: str) -> RefundResult:
        return RefundResult(ok=False, pending=True)

    def test_connection(self) -> tuple[bool, str]:
        """后台「测试连接」：默认发一次测试查单，渠道可覆写做更准确的连通性检查。"""
        from ..core.db import utcnow
        res = self.query(OrderInfo(order_no="TEST" + utcnow().strftime("%Y%m%d%H%M%S"), amount_cents=1, subject="test"))
        return True, f"连接正常（查单返回 {res.status}）"

    @classmethod
    def validate_config(cls, config: dict) -> None:
        missing = [f["label"] for f in cls.CONFIG_FIELDS if f.get("required") and not str(config.get(f["key"]) or "").strip()]
        if missing:
            raise PaymentError("缺少参数：" + "、".join(missing))
