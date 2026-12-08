"""获客回复先回哪些：起草和发送按什么顺序挑（团队设置 engage.engage_order → 获客任务 options.engage_order）。

三种顺序：
  "newest"  评论越新越先回（默认；没设过、取值不认识都按它）
  "score"   意向分越高越先回，同分的评论越新越先
  "oldest"  先找到的先回（2026-12-09 之前的做法：会先回很早的评论）

评论时间取线索的 content_at（平台上评论的时间），没有就用找到它的时间 created_at，和时间段筛选用的是同一个时间。
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import Select, func

from .models import Lead, OutreachAction

ENGAGE_ORDERS = ("newest", "score", "oldest")
DEFAULT_ENGAGE_ORDER = "newest"
ENGAGE_ORDER_NAMES = {"newest": "评论越新越先回", "score": "意向分越高越先回", "oldest": "先找到的先回"}


def valid_engage_order(value: Any) -> bool:
    return isinstance(value, str) and value in ENGAGE_ORDERS


def clean_engage_order(value: Any) -> str:
    return value if valid_engage_order(value) else DEFAULT_ENGAGE_ORDER


def lead_moment(lead: Lead | None) -> datetime | None:
    """这条评论是什么时候的。"""
    if lead is None:
        return None
    return lead.content_at or lead.created_at


def order_leads(stmt: Select, order: str) -> Select:
    """给「挑线索起草」的查询加上顺序。"""
    moment = func.coalesce(Lead.content_at, Lead.created_at)
    if order == "oldest":
        return stmt.order_by(Lead.id)
    if order == "score":
        return stmt.order_by(Lead.score.desc(), moment.desc(), Lead.id.desc())
    return stmt.order_by(moment.desc(), Lead.id.desc())


def dispatch_key(order: str, action: OutreachAction, lead: Lead | None) -> tuple[int, float, float, int]:
    """「挑已批准的回复去发」时的排序键，越小越先发。

    不是由线索来的动作（比如回复自己作品下的评论）和选了「先找到的先回」的任务，按动作的先后，排在前一组：
    别人找上门的回复不能被一大批获客回复挤到后面。
    """
    moment = lead_moment(lead)
    if lead is None or moment is None or order == "oldest":
        return (0, 0.0, 0.0, action.id)
    stamp = -moment.timestamp()
    if order == "score":
        return (1, -float(lead.score or 0), stamp, -action.id)
    return (1, 0.0, stamp, -action.id)
