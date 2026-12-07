"""战报（契约第 15.9 节）。数字全部来自库里的真实记录，折算口径取站点设置 `assistant.time_basis`。"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core import site
from ..mk import consts as mk_consts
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


def day_report(db: Session, workspace_id: int, day: str) -> dict[str, Any]:
    """某一天（北京时间）的战报。"""
    values = _read(db, workspace_id, [day])[day]
    minutes = _minutes(db)
    counts = _counts(values)
    return {
        "day": day,
        "produced": values["produced"],
        "published": values["published"],
        "replies": values["sent"],
        "leads": values["leads"],
        "qualified": values["qualified"],
        "saved_minutes": _saved(counts, minutes),
        "basis": [{"key": key, "label": label, "count": counts[key], "minutes_each": minutes[key]} for key, label in BASIS],
        "highlights": _highlights(db, workspace_id, day, values),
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


def _highlights(db: Session, workspace_id: int, day: str, values: dict[str, int]) -> list[str]:
    """这一天值得说的几件事，每一句都对得上库里的记录。"""
    start = datetime.strptime(day, "%Y-%m-%d") - timedelta(hours=8)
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
    return lines
