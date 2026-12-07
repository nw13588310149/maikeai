"""AI 配置与额度（契约第 1 节、第 12.9 节）。所有调模型的地方都走这里。

用法固定为三步，顺序不能反：

    aiquota.ensure(db, workspace_id, units)          # 1. 先看额度，不够直接抛错，不调模型
    result, usage = api.ai.xxx(aiquota.llm_config(db), ...)   # 2. 调模型；抛 AiError 时什么都不记
    aiquota.charge(db, workspace_id, units, usage)   # 3. 成功后才记用量

额度按自然月（北京时间）累计在 `usage_counters` 的 `ai_units`。

要等很久才知道成没成的（生成工作台的出图、出片）改用预扣：

    held = aiquota.hold(db, workspace_id, units, ref_type="generation", clips=1, clip_limit=3)   # 不够直接抛错
    ...                                               # 任务跑完
    aiquota.settle(db, held.id, used_units, used_clips)   # 按实际用量结算，多扣的退回
    aiquota.refund(db, held.id)                           # 失败、取消：全部退回

预扣直接记进计数，所以余额里已经扣掉了；并发提交时用带条件的 UPDATE 保证不会超扣。
"""

from __future__ import annotations

import os
from datetime import datetime

from sqlalchemy import select, update
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.orm import Session

from .. import notify
from ..ai import LlmConfig, Usage, config_from_settings
from ..core import site
from ..core.crypto import decrypt_json
from ..core.db import utcnow
from ..core.errors import AppError
from ..models import Workspace, WorkspaceSubscription
from ..workspaces.service import is_active
from . import usage as counters
from .models import QuotaHold, UsageCounter

HOLD_HELD = "held"
HOLD_SETTLED = "settled"
HOLD_REFUNDED = "refunded"


def llm_config(db: Session) -> LlmConfig:
    """站点设置里的 AI 配置（密钥解密后）；没填的项回退到环境变量。"""
    llm = site.get(db, "llm")
    api_key = decrypt_json(llm["api_key_enc"]) if llm.get("api_key_enc") else ""
    return config_from_settings(llm, api_key, os.environ)


def quota(db: Session, workspace_id: int) -> int:
    """本月额度上限；订阅无效时为 0。"""
    sub = db.scalar(select(WorkspaceSubscription).where(WorkspaceSubscription.workspace_id == workspace_id))
    return int(sub.ai_units or 0) if is_active(sub) else 0


def used(db: Session, workspace_id: int, now: datetime | None = None) -> int:
    return counters.read(db, workspace_id, "ai_units", now=now)


def remaining(db: Session, workspace_id: int, now: datetime | None = None) -> int:
    return max(0, quota(db, workspace_id) - used(db, workspace_id, now))


def ensure(db: Session, workspace_id: int, units: int, now: datetime | None = None) -> None:
    """额度不够时抛 `ai_quota_exceeded`（HTTP 402）。在调模型之前调用。"""
    if remaining(db, workspace_id, now) < units:
        raise AppError("本月的 AI 额度已经用完，升级套餐后可以继续使用", code="ai_quota_exceeded", status=402)


def charge(db: Session, workspace_id: int, units: int, usage: Usage | None = None, now: datetime | None = None) -> None:
    """模型调用成功后记用量：额度单位，以及模型实际消耗的 token（供后台看成本）。"""
    counters.bump(db, workspace_id, "ai_units", units, now=now)
    if usage is not None:
        counters.bump(db, workspace_id, "ai_tokens_in", int(usage.tokens_in or 0), now=now)
        counters.bump(db, workspace_id, "ai_tokens_out", int(usage.tokens_out or 0), now=now)


def hold(
    db: Session,
    workspace_id: int,
    units: int,
    *,
    ref_type: str,
    ref_id: int | None = None,
    clips: int = 0,
    clip_limit: int = 0,
    now: datetime | None = None,
) -> QuotaHold:
    """预扣 units 额度（和 clips 段视频）。不够时抛错，什么都不记：

    - 视频段数超过 clip_limit：`video_daily_limit`（400），文案带今天的上限；
    - 额度不够：`ai_quota_exceeded`（402），文案带这次要用多少、还剩多少。

    计数用「加上之后不超过上限才加」的一条 UPDATE 完成，两个请求同时提交、余额只够一个时只有一个能成。
    只 flush，不提交。
    """
    now = now or utcnow()
    units = max(0, int(units))
    clips = max(0, int(clips))
    day = counters.day_period(now)
    period = counters.month_period(now)
    if clips:
        # clip_limit 为 0 表示不限制每天的段数，只记账，不拦。
        if int(clip_limit) <= 0:
            counters.bump(db, workspace_id, "video_clips", clips, now=now)
        elif not _bump_within(db, workspace_id, "video_clips", day, clips, int(clip_limit)):
            raise AppError(f"今天的 AI 视频已经做满 {int(clip_limit)} 段，明天再来", code="video_daily_limit", status=400)
    limit = quota(db, workspace_id)
    if units and not _bump_within(db, workspace_id, "ai_units", period, units, limit):
        if clips:
            counters.bump(db, workspace_id, "video_clips", -clips, period=day)
        left = max(0, limit - counters.read(db, workspace_id, "ai_units", period=period))
        raise AppError(f"这次要用 {units} 额度，本月只剩 {left}。升级套餐后可以继续", code="ai_quota_exceeded", status=402)
    row = QuotaHold(workspace_id=workspace_id, ref_type=ref_type, ref_id=ref_id, period=period, units=units, day=day if clips else None, clips=clips, state=HOLD_HELD)
    db.add(row)
    db.flush()
    return row


def settle(db: Session, hold_id: int, used_units: int, used_clips: int | None = None, now: datetime | None = None) -> bool:
    """按实际用量结算一笔预扣，多扣的部分退回。这笔已经结算或退回过时什么都不做，返回 False。"""
    row = db.get(QuotaHold, hold_id)
    if row is None:
        return False
    used_units = min(max(0, int(used_units)), int(row.units or 0))
    used_clips = int(row.clips or 0) if used_clips is None else min(max(0, int(used_clips)), int(row.clips or 0))
    if not _close(db, hold_id, HOLD_SETTLED, used_units, used_clips, now):
        return False
    _give_back(db, row, int(row.units or 0) - used_units, int(row.clips or 0) - used_clips)
    return True


def refund(db: Session, hold_id: int, now: datetime | None = None) -> bool:
    """全部退回一笔预扣（失败、取消）。这笔已经结算或退回过时什么都不做，返回 False。"""
    row = db.get(QuotaHold, hold_id)
    if row is None:
        return False
    if not _close(db, hold_id, HOLD_REFUNDED, 0, 0, now):
        return False
    _give_back(db, row, int(row.units or 0), int(row.clips or 0))
    return True


def _close(db: Session, hold_id: int, state: str, used_units: int, used_clips: int, now: datetime | None) -> bool:
    # 只有还在预扣中的才改：并发的两次结算或退回只有一次生效
    result = db.execute(
        update(QuotaHold)
        .where(QuotaHold.id == hold_id, QuotaHold.state == HOLD_HELD)
        .values(state=state, used_units=used_units, used_clips=used_clips, settled_at=now or utcnow())
        .execution_options(synchronize_session=False)
    )
    if result.rowcount != 1:
        return False
    row = db.get(QuotaHold, hold_id)
    if row is not None:
        db.expire(row)
    return True


def _give_back(db: Session, row: QuotaHold, units: int, clips: int) -> None:
    # 退回记在预扣时的那个月、那一天，月初退上个月的不会多出这个月的额度
    if units > 0:
        counters.bump(db, row.workspace_id, "ai_units", -units, period=row.period)
    if clips > 0 and row.day:
        counters.bump(db, row.workspace_id, "video_clips", -clips, period=row.day)


def _bump_within(db: Session, workspace_id: int, metric: str, period: str, value: int, limit: int) -> bool:
    """计数加 value，加完不超过 limit 才加。加上了返回 True。"""
    if value > limit:
        return False
    insert = postgresql.insert if db.get_bind().dialect.name == "postgresql" else sqlite.insert
    db.execute(
        insert(UsageCounter)
        .values(workspace_id=workspace_id, account_id=0, period=period, metric=metric, value=0)
        .on_conflict_do_nothing(index_elements=["workspace_id", "account_id", "period", "metric"])
    )
    result = db.execute(
        update(UsageCounter)
        .where(
            UsageCounter.workspace_id == workspace_id,
            UsageCounter.account_id == 0,
            UsageCounter.period == period,
            UsageCounter.metric == metric,
            UsageCounter.value + value <= limit,
        )
        .values(value=UsageCounter.value + value)
        .execution_options(synchronize_session=False)
    )
    return result.rowcount == 1


def notify_exhausted(db: Session, workspace_id: int, now: datetime | None = None) -> bool:
    """额度用完时给工作区所有者发一条站内信，每个自然月只发一次。返回这次是否真的发了。"""
    workspace = db.get(Workspace, workspace_id)
    if workspace is None:
        return False
    month = counters.month_period(now)
    sent = notify.send(
        db,
        workspace.owner_id,
        "marketing",
        "本月 AI 额度已用完",
        "新线索的评估和话术起草已经暂停。升级套餐后会自动恢复，下个月 1 日额度也会重置。",
        "/plan",
        f"ai-quota:{workspace_id}:{month}",
    )
    db.flush()
    return bool(sent)
