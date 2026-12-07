"""相对时间文本转 UTC。页面上的「3天前」「昨天 12:30」「11-02」都按北京时间理解。"""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

BJ = timezone(timedelta(hours=8))

_ISO = re.compile(r"^\d{4}-\d{2}-\d{2}")


def to_iso(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    dt = dt.astimezone(timezone.utc).replace(microsecond=0)
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_iso(value: str) -> datetime:
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    dt = datetime.fromisoformat(text)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=BJ)
    return dt.astimezone(timezone.utc)


def parse_relative_time(text: str, now: datetime | None = None) -> datetime:
    """把页面上的相对时间或短日期解析成带时区的 UTC 时间。

    无法识别时抛 ValueError。`now` 默认取当前 UTC，测试可传入固定时刻。
    """
    if now is None:
        now = datetime.now(timezone.utc)
    elif now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    else:
        now = now.astimezone(timezone.utc)
    raw = re.sub(r"\s+", " ", (text or "").strip())
    if not raw:
        raise ValueError("空的时间文本")
    if _ISO.match(raw):
        return parse_iso(raw)
    if raw in {"刚刚", "刚才"}:
        return now

    now_bj = now.astimezone(BJ)
    named = _named_day(raw, now_bj)
    if named is not None:
        return named
    relative = _relative_offset(raw, now)
    if relative is not None:
        return relative
    short = _month_day(raw, now_bj)
    if short is not None:
        return short
    raise ValueError(f"无法解析时间: {raw}")


def _named_day(raw: str, now_bj: datetime) -> datetime | None:
    m = re.fullmatch(r"(昨天|前天|今天)(?:\s*(\d{1,2}):(\d{2}))?", raw)
    if not m:
        return None
    shift = {"今天": 0, "昨天": 1, "前天": 2}[m.group(1)]
    day = now_bj.date() - timedelta(days=shift)
    hour = int(m.group(2) or 0)
    minute = int(m.group(3) or 0)
    local = datetime(day.year, day.month, day.day, hour, minute, tzinfo=BJ)
    return local.astimezone(timezone.utc)


def _relative_offset(raw: str, now: datetime) -> datetime | None:
    m = re.fullmatch(r"(\d+)\s*(秒|分钟|小时|天|周|个月|月)前", raw)
    if not m:
        return None
    n = int(m.group(1))
    unit = m.group(2)
    if unit == "秒":
        return now - timedelta(seconds=n)
    if unit == "分钟":
        return now - timedelta(minutes=n)
    if unit == "小时":
        return now - timedelta(hours=n)
    if unit == "天":
        return now - timedelta(days=n)
    if unit == "周":
        return now - timedelta(weeks=n)
    return now - timedelta(days=30 * n)


def _month_day(raw: str, now_bj: datetime) -> datetime | None:
    m = re.fullmatch(r"(\d{1,2})-(\d{1,2})(?:\s+(\d{1,2}):(\d{2}))?", raw)
    if not m:
        return None
    month, day = int(m.group(1)), int(m.group(2))
    hour = int(m.group(3) or 0)
    minute = int(m.group(4) or 0)
    year = now_bj.year
    try:
        local = datetime(year, month, day, hour, minute, tzinfo=BJ)
    except ValueError as exc:
        raise ValueError(f"无法解析时间: {raw}") from exc
    if local.date() > now_bj.date():
        local = local.replace(year=year - 1)
    return local.astimezone(timezone.utc)
