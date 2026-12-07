"""通用底座取营销域统计的固定入口（契约第 12.3 节）。

通用底座（工作区接口、管理端工作区与看板接口）只调用这里的函数，
不直接查询营销域的表。函数签名和返回结构是约定，营销域实现时只替换函数体。
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..core.util import iso
from . import consts
from .limits import month_period, today_period
from .merchant_routes import account_out
from .models import OutreachAction, PlatformAccount, Product, Campaign, Runner, UsageCounter
from .utils import is_runner_online, runner_row

def workspace_usage(db: Session, workspace_id: int) -> dict[str, Any]:
    """工作区当前用量，供 `GET /workspace` 使用。

    返回::

        {
            "ai_used": 本自然月已用的 AI 额度,
            "seats_used": {"local": 本地执行位已用数, "cloud": 云端位已用数},
            "onboarding": {"runner": bool, "account": bool, "product": bool, "campaign": bool},
        }
    """
    ai_used = db.scalar(
        select(UsageCounter.value).where(
            UsageCounter.workspace_id == workspace_id,
            UsageCounter.account_id == 0,
            UsageCounter.period == month_period(),
            UsageCounter.metric == "ai_units",
        )
    ) or 0
    local = _account_count(db, workspace_id, consts.RUNTIME_LOCAL)
    cloud = _account_count(db, workspace_id, consts.RUNTIME_CLOUD)
    return {
        "ai_used": ai_used,
        "seats_used": {"local": local, "cloud": cloud},
        "onboarding": {
            "runner": db.scalar(select(func.count()).select_from(Runner).where(Runner.workspace_id == workspace_id)) > 0,
            "account": db.scalar(
                select(func.count()).select_from(PlatformAccount).where(
                    PlatformAccount.workspace_id == workspace_id,
                    PlatformAccount.warmup_from.is_not(None),
                )
            ) > 0,
            "product": db.scalar(select(func.count()).select_from(Product).where(Product.workspace_id == workspace_id)) > 0,
            "campaign": db.scalar(select(func.count()).select_from(Campaign).where(Campaign.workspace_id == workspace_id)) > 0,
        },
    }


def admin_workspace_counts(db: Session, workspace_ids: list[int]) -> dict[int, dict[str, int]]:
    """管理端工作区列表每行的统计。

    返回 `{workspace_id: {"accounts": 未移除的平台账号数, "runners_online": 在线执行端数, "ai_used": 本月已用额度}}`，
    传入的每个 id 都要有一项。
    """
    out = {wid: {"accounts": 0, "runners_online": 0, "ai_used": 0} for wid in workspace_ids}
    for wid in workspace_ids:
        out[wid]["accounts"] = db.scalar(
            select(func.count()).select_from(PlatformAccount).where(
                PlatformAccount.workspace_id == wid,
                PlatformAccount.state != consts.ACCOUNT_REMOVED,
            )
        ) or 0
        out[wid]["runners_online"] = sum(
            1 for row in db.scalars(select(Runner).where(Runner.workspace_id == wid, Runner.revoked_at.is_(None))).all()
            if is_runner_online(row)
        )
        out[wid]["ai_used"] = db.scalar(
            select(UsageCounter.value).where(
                UsageCounter.workspace_id == wid,
                UsageCounter.account_id == 0,
                UsageCounter.period == month_period(),
                UsageCounter.metric == "ai_units",
            )
        ) or 0
    return out


def admin_workspace_detail(db: Session, workspace_id: int) -> dict[str, list[dict[str, Any]]]:
    """管理端工作区详情里的营销域部分。

    返回 `{"accounts": [...], "runners": [...], "actions": [最近 20 条触达动作]}`，
    每项的结构与商家端的 Account、执行端列表行、Action 相同。
    """
    accounts = db.scalars(
        select(PlatformAccount).where(
            PlatformAccount.workspace_id == workspace_id,
            PlatformAccount.state != consts.ACCOUNT_REMOVED,
        ).order_by(PlatformAccount.id.desc())
    ).all()
    runners = db.scalars(
        select(Runner).where(Runner.workspace_id == workspace_id, Runner.revoked_at.is_(None)).order_by(Runner.id.desc())
    ).all()
    actions = db.scalars(
        select(OutreachAction).where(OutreachAction.workspace_id == workspace_id).order_by(OutreachAction.id.desc()).limit(20)
    ).all()
    return {
        "accounts": [account_out(db, row) for row in accounts],
        "runners": [runner_row(db, row) for row in runners],
        "actions": [_action_row(row) for row in actions],
    }


def admin_dashboard(db: Session, days: list[str]) -> dict[str, Any]:
    """管理端看板里的营销域指标（契约第 12.4 节）。

    `days` 是看板趋势图用到的日期（北京时间 `YYYY-MM-DD`，升序，最后一个是今天）。

    返回::

        {
            "runners_online": 在线执行端数,
            "sent_today": 今日触达数（全部工作区，已发出与结果不确定的都算）,
            "ai_units_month": 本自然月 AI 用量（全部工作区）,
            "sent_by_day": {日期: 当天触达数},   # days 里的每个日期都要有一项
        }
    """
    today = days[-1] if days else today_period()
    sent_by_day = {day: 0 for day in days}
    rows = db.execute(
        select(UsageCounter.period, func.coalesce(func.sum(UsageCounter.value), 0)).where(
            UsageCounter.account_id == 0,
            UsageCounter.metric == "sent",
            UsageCounter.period.in_(days),
        ).group_by(UsageCounter.period)
    ).all()
    for day, value in rows:
        sent_by_day[day] = int(value or 0)
    ai_units = db.scalar(
        select(func.coalesce(func.sum(UsageCounter.value), 0)).where(
            UsageCounter.account_id == 0,
            UsageCounter.period == month_period(),
            UsageCounter.metric == "ai_units",
        )
    ) or 0
    runners_online = sum(
        1 for row in db.scalars(select(Runner).where(Runner.revoked_at.is_(None))).all() if is_runner_online(row)
    )
    return {
        "runners_online": runners_online,
        "sent_today": sent_by_day.get(today, 0),
        "ai_units_month": int(ai_units),
        "sent_by_day": sent_by_day,
    }


def _account_count(db: Session, workspace_id: int, runtime: str) -> int:
    return db.scalar(
        select(func.count()).select_from(PlatformAccount).where(
            PlatformAccount.workspace_id == workspace_id,
            PlatformAccount.runtime == runtime,
            PlatformAccount.state != consts.ACCOUNT_REMOVED,
        )
    ) or 0


def _action_row(action: OutreachAction) -> dict[str, Any]:
    return {
        "id": action.id,
        "kind": action.kind,
        "origin": action.origin,
        "platform": action.platform,
        "state": action.state,
        "text": action.text,
        "check": action.check_result,
        "edited": action.edited,
        "target_name": action.target_name,
        "error_code": action.error_code,
        "error": action.error,
        "artifact_id": action.artifact_id,
        "approved_at": iso(action.approved_at),
        "sent_at": iso(action.sent_at),
        "created_at": iso(action.created_at),
    }
