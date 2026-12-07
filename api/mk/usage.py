"""用量计数（`usage_counters`）的唯一读写入口。

所有计数都走这里的 `bump` 和 `read`，不要自己查出一行再改、再 `db.add`：
会话关闭了自动 flush，同一次请求里连加两次会插入两行而撞唯一约束；
定时任务和接口同时加也会互相覆盖。`bump` 用一条 INSERT ... ON CONFLICT DO UPDATE 完成，
SQLite 和 PostgreSQL 都是原子的。

日期一律按北京时间：按天的指标 period 为 `YYYY-MM-DD`，按月的为 `YYYY-MM`。
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.orm import Session

from ..core.util import CN_TZ
from .models import UsageCounter

# 按自然月累计的指标（工作区级，account_id=0）
MONTHLY_METRICS = frozenset({"ai_units", "ai_tokens_in", "ai_tokens_out"})
# 按天按账号累计的指标
ACCOUNT_METRICS = frozenset({"reply", "comment", "dm", "read", "publish", "browse", "like", "favorite", "follow"})
# 按天按工作区累计的指标
WORKSPACE_METRICS = frozenset({"leads", "qualified", "sent", "replies", "produced", "produced_video", "published", "video_clips"})


def beijing(now: datetime | None = None) -> datetime:
    """把时间换算成北京时间。不带时区的时间按 UTC 处理（库里的时间都是这样）。"""
    if now is None:
        return datetime.now(CN_TZ)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    return now.astimezone(CN_TZ)


def day_period(now: datetime | None = None) -> str:
    return beijing(now).strftime("%Y-%m-%d")


def month_period(now: datetime | None = None) -> str:
    return beijing(now).strftime("%Y-%m")


def recent_days(count: int, now: datetime | None = None) -> list[str]:
    """最近 count 天的日期（北京时间，升序，最后一个是今天）。"""
    today = beijing(now)
    return [(today - timedelta(days=offset)).strftime("%Y-%m-%d") for offset in range(count - 1, -1, -1)]


def period_for(metric: str, now: datetime | None = None) -> str:
    return month_period(now) if metric in MONTHLY_METRICS else day_period(now)


def bump(
    db: Session,
    workspace_id: int,
    metric: str,
    value: int = 1,
    *,
    account_id: int = 0,
    now: datetime | None = None,
    period: str | None = None,
) -> None:
    """给计数加 value（可以为负）。原子操作，不需要调用方先查。"""
    if not value:
        return
    insert = postgresql.insert if db.get_bind().dialect.name == "postgresql" else sqlite.insert
    stmt = insert(UsageCounter).values(
        workspace_id=workspace_id,
        account_id=account_id,
        period=period or period_for(metric, now),
        metric=metric,
        value=int(value),
    )
    stmt = stmt.on_conflict_do_update(
        index_elements=["workspace_id", "account_id", "period", "metric"],
        set_={"value": UsageCounter.value + stmt.excluded.value},
    )
    db.execute(stmt)


def read(
    db: Session,
    workspace_id: int,
    metric: str,
    *,
    account_id: int = 0,
    now: datetime | None = None,
    period: str | None = None,
) -> int:
    """读一个计数，没有记录时为 0。直接查列，不经过会话里可能过期的对象。"""
    return db.scalar(
        select(UsageCounter.value).where(
            UsageCounter.workspace_id == workspace_id,
            UsageCounter.account_id == account_id,
            UsageCounter.period == (period or period_for(metric, now)),
            UsageCounter.metric == metric,
        )
    ) or 0


def read_days(db: Session, workspace_id: int, metric: str, days: list[str], *, account_id: int = 0) -> dict[str, int]:
    """一次读出若干天的计数，返回 `{日期: 值}`，没有记录的日期为 0。"""
    rows = db.execute(
        select(UsageCounter.period, UsageCounter.value).where(
            UsageCounter.workspace_id == workspace_id,
            UsageCounter.account_id == account_id,
            UsageCounter.metric == metric,
            UsageCounter.period.in_(days),
        )
    ).all()
    found = {period: int(value) for period, value in rows}
    return {day: found.get(day, 0) for day in days}
