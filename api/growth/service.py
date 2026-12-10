"""注册来源和首页漏斗。

只收这几样：浏览器里随机生成的访客编号（不是设备指纹）、事件名、页面路径、来源（utm 参数、来源网站的域名、落地页）。
不收 IP、不收完整的来源网址（只留域名），隐私政策里写的就是这些。
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta
from typing import Any
from urllib.parse import urlsplit

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..core.db import utcnow
from ..models import FunnelEvent, User

# 漏斗按这个顺序排；card_save 是旁支（存定位卡图片），不算一步
STEPS: tuple[tuple[str, str], ...] = (
    ("visit", "打开首页"),
    ("chat_start", "开始聊"),
    ("card_ready", "拿到定位卡"),
    ("register", "注册"),
)
EVENTS = {key for key, _ in STEPS} | {"card_save"}

_VISITOR_RE = re.compile(r"^[A-Za-z0-9_-]{8,40}$")
_TEXT_RE = re.compile(r"[^\w\-.:/@#%+=~]", re.UNICODE)
_SOURCE_KEYS = ("utm_source", "utm_medium", "utm_campaign", "utm_content", "utm_term")


def bj_day(at: datetime | None = None) -> str:
    return ((at or utcnow()) + timedelta(hours=8)).strftime("%Y-%m-%d")


def clean_visitor(value: Any) -> str | None:
    value = str(value or "").strip()
    return value if _VISITOR_RE.match(value) else None


def _short(value: Any, limit: int) -> str:
    return _TEXT_RE.sub("", str(value or "").strip())[:limit]


def _host(url: Any) -> str:
    try:
        host = (urlsplit(str(url or "")).hostname or "").lower()
    except ValueError:
        return ""
    return host[4:] if host.startswith("www.") else host


def clean_source(raw: Any, own_host: str = "") -> dict[str, str] | None:
    """前端传来的来源整理成固定几项。来源网址只留域名；本站自己的域名当作没有来源。"""
    if not isinstance(raw, dict):
        return None
    out = {key: _short(raw.get(key), 60) for key in _SOURCE_KEYS}
    ref = _host(raw.get("referrer"))
    out["referrer"] = "" if ref and own_host and ref == _host(f"//{own_host}") else ref[:80]
    landing = str(raw.get("landing") or "").strip()
    out["landing"] = _short(landing.split("?", 1)[0], 120) if landing.startswith("/") else ""
    out = {key: value for key, value in out.items() if value}
    return out or None


def source_label(src: dict[str, str] | None) -> str:
    """一个来源归成一类，统计页按它分组：utm 优先，其次来源网站，都没有就是直接打开。"""
    if not src:
        return "direct"
    if src.get("utm_source"):
        return f"utm:{src['utm_source']}"[:60]
    if src.get("referrer"):
        return f"ref:{src['referrer']}"[:60]
    return "direct"


def record(db: Session, event: str, visitor_id: str | None, *, path: str = "", source: dict | None = None,
           user_id: int | None = None) -> bool:
    """记一次事件。同一访客同一天同一事件只记一次，重复的直接忽略。返回这次有没有新记下来。"""
    if event not in EVENTS or not visitor_id:
        return False
    day = bj_day()
    exists = db.scalar(select(FunnelEvent.id).where(
        FunnelEvent.day == day, FunnelEvent.visitor_id == visitor_id, FunnelEvent.event == event))
    if exists:
        return False
    row = FunnelEvent(day=day, visitor_id=visitor_id, event=event, user_id=user_id,
                      path=_short(path.split("?", 1)[0], 200) or None, source=source_label(source))
    try:
        with db.begin_nested():
            db.add(row)
    except IntegrityError:
        return False
    return True


def _days(days: int) -> list[str]:
    today = utcnow() + timedelta(hours=8)
    return [(today - timedelta(days=offset)).strftime("%Y-%m-%d") for offset in range(days - 1, -1, -1)]


def funnel(db: Session, days: int) -> dict[str, Any]:
    """最近几天的漏斗：每天每一步多少个访客；按来源拆开的注册数和转化。"""
    periods = _days(days)
    start = periods[0]
    rows = db.execute(
        select(FunnelEvent.day, FunnelEvent.event, func.count())
        .where(FunnelEvent.day >= start)
        .group_by(FunnelEvent.day, FunnelEvent.event)
    ).all()
    by_day = {day: {key: 0 for key in EVENTS} for day in periods}
    for day, event, count in rows:
        if day in by_day and event in by_day[day]:
            by_day[day][event] = int(count)
    totals = {key: sum(values[key] for values in by_day.values()) for key in EVENTS}

    # 按来源：打开首页的访客数（漏斗里的来源是第一次打开时记下的）和注册人数（用户表里的注册来源）
    visits = dict(db.execute(
        select(FunnelEvent.source, func.count(func.distinct(FunnelEvent.visitor_id)))
        .where(FunnelEvent.day >= start, FunnelEvent.event == "visit")
        .group_by(FunnelEvent.source)
    ).all())
    since = datetime.strptime(start, "%Y-%m-%d") - timedelta(hours=8)
    users = db.execute(select(User.signup_source, User.parent_id).where(User.created_at >= since, User.role == "user")).all()
    signups: dict[str, int] = {}
    invited = 0
    landings: dict[str, int] = {}
    for src, parent_id in users:
        label = source_label(src if isinstance(src, dict) else None)
        signups[label] = signups.get(label, 0) + 1
        invited += 1 if parent_id else 0
        landing = (src or {}).get("landing") if isinstance(src, dict) else None
        if landing:
            landings[landing] = landings.get(landing, 0) + 1
    labels = sorted(set(visits) | set(signups), key=lambda k: (-signups.get(k, 0), -int(visits.get(k) or 0), k or ""))
    sources = [{"source": label or "direct", "visitors": int(visits.get(label) or 0), "signups": signups.get(label, 0)}
               for label in labels]
    return {
        "days": days,
        "steps": [{"key": key, "label": label, "count": totals[key]} for key, label in STEPS],
        "card_saves": totals["card_save"],
        "trend": [{"day": day, **{key: by_day[day][key] for key, _ in STEPS}} for day in periods],
        "sources": sources[:30],
        "landings": [{"landing": k, "signups": v} for k, v in sorted(landings.items(), key=lambda kv: -kv[1])[:20]],
        "signups": len(users),
        "invited_signups": invited,
    }
