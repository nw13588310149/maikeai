"""客户筛选与互动时间范围解析（按东八区自然日对齐，转换为库里的 naive UTC 时间）。"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from typing import Any

from ..core.db import utcnow

CN_TZ = timezone(timedelta(hours=8))
TIME_RANGES = ("", "today", "week", "month", "year", "custom")


def clean_date_str(value: Any) -> str:
    """规范化 YYYY-MM-DD 字符串；非法或空值返回空串。"""
    text = str(value or "").strip()
    if not text:
        return ""
    try:
        return date.fromisoformat(text[:10]).isoformat()
    except ValueError:
        return ""


def valid_time_range(value: Any) -> bool:
    return isinstance(value, str) and value in TIME_RANGES


def valid_date_str(value: Any) -> bool:
    if value is None or value == "":
        return True
    if not isinstance(value, str):
        return False
    text = value.strip()
    if not text:
        return True
    if len(text) != 10:
        return False
    try:
        date.fromisoformat(text)
    except ValueError:
        return False
    return True


def _local_midnight_to_utc(day: date) -> datetime:
    dt = datetime.combine(day, time.min, tzinfo=CN_TZ)
    return dt.astimezone(timezone.utc).replace(tzinfo=None)


def parse_date_boundary(value: str | None, *, end: bool = False) -> datetime | None:
    """把 YYYY-MM-DD 或 ISO 时间串转成 naive UTC 边界。end=True 时按当日 24:00（次日 00:00）算半开区间。"""
    text = str(value or "").strip()
    if not text:
        return None
    if len(text) == 10:
        try:
            day = date.fromisoformat(text)
        except ValueError:
            return None
        if end:
            day = day + timedelta(days=1)
        return _local_midnight_to_utc(day)
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=CN_TZ)
    return parsed.astimezone(timezone.utc).replace(tzinfo=None)


def resolve_time_window(
    mode: str | None,
    date_from: str | None = None,
    date_to: str | None = None,
    *,
    now: datetime | None = None,
) -> tuple[datetime | None, datetime | None]:
    """根据预设（today/week/month/year/custom）或起止日期，返回 (start_utc, end_utc) 半开区间。"""
    kind = str(mode or "").strip().lower()
    base = (now or utcnow()).replace(tzinfo=timezone.utc).astimezone(CN_TZ).date()
    if kind == "today":
        return _local_midnight_to_utc(base), _local_midnight_to_utc(base + timedelta(days=1))
    if kind == "week":
        monday = base - timedelta(days=base.weekday())
        return _local_midnight_to_utc(monday), _local_midnight_to_utc(base + timedelta(days=1))
    if kind == "month":
        first = base.replace(day=1)
        return _local_midnight_to_utc(first), _local_midnight_to_utc(base + timedelta(days=1))
    if kind == "year":
        first = base.replace(month=1, day=1)
        return _local_midnight_to_utc(first), _local_midnight_to_utc(base + timedelta(days=1))
    if kind == "custom" or date_from or date_to:
        return parse_date_boundary(date_from, end=False), parse_date_boundary(date_to, end=True)
    return None, None


def in_time_window(moment: datetime | None, start: datetime | None, end: datetime | None) -> bool:
    """判断时间是否落在 [start, end) 内。没有限制时永远返回 True；有限制但 moment 为空时返回 False。"""
    if start is None and end is None:
        return True
    if moment is None:
        return False
    if moment.tzinfo is not None:
        moment = moment.astimezone(timezone.utc).replace(tzinfo=None)
    if start is not None and moment < start:
        return False
    if end is not None and moment >= end:
        return False
    return True
