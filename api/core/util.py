from __future__ import annotations

import secrets
from datetime import datetime, timedelta, timezone

CN_TZ = timezone(timedelta(hours=8))


def new_order_no(prefix: str = "W") -> str:
    """订单号：前缀 + 北京时间到秒 + 6 位随机数，32 位以内，各渠道都接受。"""
    return f"{prefix}{datetime.now(CN_TZ).strftime('%Y%m%d%H%M%S')}{secrets.randbelow(10**6):06d}"


def yuan(cents: int) -> str:
    return f"{cents / 100:.2f}"


def to_cents(yuan_text: str | float | int) -> int:
    from decimal import ROUND_HALF_UP, Decimal
    return int((Decimal(str(yuan_text)) * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def iso(dt: datetime | None) -> str | None:
    """数据库里的 UTC 时间转成带时区的 ISO 字符串给前端。"""
    if dt is None:
        return None
    return dt.replace(tzinfo=timezone.utc).isoformat().replace("+00:00", "Z")


def cn_now() -> datetime:
    return datetime.now(CN_TZ)


def mask_phone(phone: str | None) -> str | None:
    if not phone:
        return phone
    return phone[:3] + "****" + phone[-4:] if len(phone) >= 7 else phone
