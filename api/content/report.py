"""战报（契约第 15.9 节）。数字全部来自库里的真实记录，折算口径取站点设置 `assistant.time_basis`。"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from ..core import site
from ..mk import consts as mk_consts
from ..mk.models import Item, Lead
from ..mk.usage import read_days, recent_days
from . import consts
from .models import ContentItem, Publication

# 折算口径的五项：站点设置里的键 → 给商家看的说法
BASIS: tuple[tuple[str, str], ...] = (
    ("image_text", "写一条图文"),
    ("video", "做一条视频"),
    ("publish", "发布一次"),
    ("reply", "回复一条评论"),
    ("screen", "筛一条评论"),
)
_METRICS = ("produced", "produced_video", "published", "sent", "leads", "qualified")


def _minutes(db: Session) -> dict[str, float]:
    """每做一件事按多少分钟算。设置里缺的、写错的项用默认值。"""
    defaults = site.DEFAULTS["assistant"]["time_basis"]
    configured = (site.get(db, "assistant") or {}).get("time_basis")
    configured = configured if isinstance(configured, dict) else {}
    out: dict[str, float] = {}
    for key, _label in BASIS:
        value = configured.get(key, defaults[key])
        if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0:
            value = defaults[key]
        out[key] = value
    return out


def _counts(values: dict[str, int]) -> dict[str, int]:
    """五项各做了几次。`produced` 含视频，图文数要减掉视频数；回复数是发出去的触达数，筛评论数是采集到的线索数。"""
    return {
        "image_text": max(0, values["produced"] - values["produced_video"]),
        "video": values["produced_video"],
        "publish": values["published"],
        "reply": values["sent"],
        "screen": values["leads"],
    }


def _saved(counts: dict[str, int], minutes: dict[str, float]) -> int:
    # 四舍五入到整分钟（半分钟进位）
    return int(sum(counts[key] * minutes[key] for key, _label in BASIS) + 0.5)


def _read(db: Session, workspace_id: int, days: list[str]) -> dict[str, dict[str, int]]:
    by_metric = {metric: read_days(db, workspace_id, metric, days) for metric in _METRICS}
    return {day: {metric: by_metric[metric][day] for metric in _METRICS} for day in days}


def _day_window(day: str) -> tuple[datetime, datetime]:
    """北京时间的一天换成库里的 UTC 起止。"""
    start = datetime.strptime(day, "%Y-%m-%d") - timedelta(hours=8)
    return start, start + timedelta(days=1)


def won_count(db: Session, workspace_id: int, day: str) -> int:
    """这一天标成「成交」的客人数。客人的状态由商家在客户页里改，按最后一次改动的时间算到那一天。"""
    start, end = _day_window(day)
    return int(db.scalar(select(func.count()).select_from(Lead).where(
        Lead.workspace_id == workspace_id, Lead.status == mk_consts.LEAD_WON,
        Lead.updated_at >= start, Lead.updated_at < end)) or 0)


def top_content(db: Session, workspace_id: int, day: str, days: int = 7, limit: int = 3) -> list[dict[str, Any]]:
    """截至这一天的最近几天里，带来客人最多的内容（按帖子算）。

    客人 = 评论区找到的、意向达标及之后各状态的人，加上成交的。帖子是我们自己发的（发布记录里平台编号对得上），
    `ours` 为真、标题用我们的内容标题；否则是获客去看的别人的帖子，标题用帖子自己的。策划排选题时参考这一项。
    """
    _start, end = _day_window(day)
    start = end - timedelta(days=days)
    states = (*mk_consts.LEAD_PROSPECT_STATES, mk_consts.LEAD_WON)
    won = func.sum(case((Lead.status == mk_consts.LEAD_WON, 1), else_=0))
    rows = db.execute(
        select(Lead.item_id, func.count().label("n"), won.label("won"))
        .where(Lead.workspace_id == workspace_id, Lead.status.in_(states), Lead.created_at >= start, Lead.created_at < end)
        .group_by(Lead.item_id)
        .order_by(func.count().desc(), Lead.item_id)
        .limit(limit)
    ).all()
    if not rows:
        return []
    items = {item.id: item for item in db.scalars(select(Item).where(Item.id.in_([row[0] for row in rows])))}
    refs = [(item.platform, item.platform_item_id) for item in items.values()]
    own: dict[tuple[str, str], str] = {}
    if refs:
        for publication, content in db.execute(
            select(Publication, ContentItem)
            .join(ContentItem, Publication.content_id == ContentItem.id)
            .where(Publication.workspace_id == workspace_id,
                   Publication.platform_ref.in_([ref for _platform, ref in refs]))
        ).all():
            own[(publication.platform, publication.platform_ref or "")] = content.title or ""
    out: list[dict[str, Any]] = []
    for item_id, count, won_n in rows:
        item = items.get(item_id)
        if item is None:
            continue
        ours = own.get((item.platform, item.platform_item_id))
        out.append({
            "title": (ours or item.title or (item.content or "")[:40] or "（没有标题）")[:80],
            "platform": item.platform,
            "url": item.url,
            "ours": ours is not None,
            "leads": int(count),
            "won": int(won_n or 0),
        })
    return out


def day_report(db: Session, workspace_id: int, day: str) -> dict[str, Any]:
    """某一天（北京时间）的战报。"""
    values = _read(db, workspace_id, [day])[day]
    minutes = _minutes(db)
    counts = _counts(values)
    won = won_count(db, workspace_id, day)
    return {
        "day": day,
        "produced": values["produced"],
        "published": values["published"],
        "replies": values["sent"],
        "leads": values["leads"],
        "qualified": values["qualified"],
        "won": won,
        "saved_minutes": _saved(counts, minutes),
        "basis": [{"key": key, "label": label, "count": counts[key], "minutes_each": minutes[key]} for key, label in BASIS],
        "highlights": _highlights(db, workspace_id, day, values, won),
        "top_content": top_content(db, workspace_id, day),
    }


def recent_reports(db: Session, workspace_id: int, days: int) -> list[dict[str, Any]]:
    """最近几天的数字，升序，最后一个是今天。"""
    periods = recent_days(days)
    minutes = _minutes(db)
    values = _read(db, workspace_id, periods)
    return [
        {
            "day": day,
            "produced": values[day]["produced"],
            "published": values[day]["published"],
            "replies": values[day]["sent"],
            "leads": values[day]["leads"],
            "saved_minutes": _saved(_counts(values[day]), minutes),
        }
        for day in periods
    ]


def _highlights(db: Session, workspace_id: int, day: str, values: dict[str, int], won: int = 0) -> list[str]:
    """这一天值得说的几件事，每一句都对得上库里的记录。"""
    start, _end = _day_window(day)
    rows = db.execute(
        select(Publication, ContentItem)
        .join(ContentItem, Publication.content_id == ContentItem.id)
        .where(
            Publication.workspace_id == workspace_id,
            Publication.state == consts.PUB_PUBLISHED,
            Publication.published_at >= start,
            Publication.published_at < start + timedelta(days=1),
        )
        .order_by(Publication.published_at)
        .limit(2)
    ).all()
    lines = [f"《{item.title}》发到了{mk_consts.PLATFORM_NAMES.get(publication.platform, publication.platform)}" for publication, item in rows]
    if values["produced"]:
        lines.append(f"创作做好了 {values['produced']} 条内容")
    if values["qualified"]:
        lines.append(f"评论区找到 {values['qualified']} 位意向明确的客人")
    if won:
        lines.append(f"{won} 位客人标成了成交")
    return lines
