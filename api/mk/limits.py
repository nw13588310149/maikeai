"""账号发送节奏与新号放量计算。"""

from __future__ import annotations

import math
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core import site
from ..core.util import CN_TZ
from ..models import WorkspaceSubscription
from . import consts
from .models import Job, PlatformAccount, UsageCounter
from .utils import usage_value

LIMIT_KEYS = ("daily_reply", "daily_comment", "daily_dm", "daily_publish", "min_gap_s", "max_gap_s", "publish_gap_s", "read_per_hour")
CAP_KEYS = ("reply", "comment", "dm", "publish")


def today_period(now: datetime | None = None) -> str:
    """返回北京时间的日期字符串。"""
    dt = now or datetime.now(CN_TZ)
    if dt.tzinfo is None:
        dt = (dt + timedelta(hours=8)).replace(tzinfo=CN_TZ)
    else:
        dt = dt.astimezone(CN_TZ)
    return dt.strftime("%Y-%m-%d")


def month_period(now: datetime | None = None) -> str:
    """返回北京时间的月份字符串。"""
    return today_period(now)[:7]


def platform_defaults(settings: dict[str, Any], platform: str) -> dict[str, int]:
    """取平台默认限额，平台未配置时回退到 *。"""
    limits = settings.get("platforms") or {}
    data = limits.get(platform) or limits.get("*") or {}
    from ..content.defaults import PUBLISH_LIMIT_DEFAULTS

    values = {key: int(data.get(key, 0)) for key in LIMIT_KEYS}
    publish_defaults = PUBLISH_LIMIT_DEFAULTS["daily_publish"]
    values["daily_publish"] = int(data.get("daily_publish", publish_defaults.get(platform, publish_defaults["*"])))
    values["publish_gap_s"] = int(data.get("publish_gap_s", PUBLISH_LIMIT_DEFAULTS["publish_gap_s"]))
    return values


def effective_limits(db: Session, account: PlatformAccount) -> dict[str, int]:
    """站点默认值叠加账号自定义值。"""
    settings = site.get(db, "limits")
    values = platform_defaults(settings, account.platform)
    custom = account.limits or {}
    for key in LIMIT_KEYS:
        if key in custom:
            values[key] = int(custom[key])
    return values


def validate_custom_limits(db: Session, platform: str, values: dict[str, Any]) -> dict[str, int]:
    """校验账号自定义限额。"""
    settings = site.get(db, "limits")
    max_values = dict(settings.get("max") or {})
    # 库里存的是加发布之前的 limits 时没有这个键，封顶不能因此失效
    from ..content.defaults import PUBLISH_LIMIT_DEFAULTS

    max_values.setdefault("daily_publish", PUBLISH_LIMIT_DEFAULTS["daily_publish_max"])
    out: dict[str, int] = {}
    for key, raw in values.items():
        if key not in LIMIT_KEYS:
            raise ValueError(f"{key} 不支持调整")
        if raw is None:
            continue
        if isinstance(raw, bool) or not isinstance(raw, int):
            raise ValueError(f"{key} 需要是整数")
        if key == "publish_gap_s":
            minimum = int(max_values.get("publish_gap_s", 60))
            if raw < minimum:
                raise ValueError(f"publish_gap_s 不能低于 {minimum}")
        elif key == "min_gap_s":
            minimum = int(max_values.get("min_gap_s", 60))
            if raw < minimum:
                raise ValueError(f"min_gap_s 不能低于 {minimum}")
        elif key in max_values and raw > int(max_values[key]):
            raise ValueError(f"{key} 不能超过 {max_values[key]}")
        if raw < 0:
            raise ValueError(f"{key} 不能小于 0")
        out[key] = raw
    merged = platform_defaults(settings, platform)
    merged.update(out)
    if merged["min_gap_s"] > merged["max_gap_s"]:
        raise ValueError("min_gap_s 不能大于 max_gap_s")
    return out


def caps_today(db: Session, account: PlatformAccount, now: datetime | None = None) -> dict[str, int]:
    """按新号放量规则计算今日可发送上限。"""
    limits = effective_limits(db, account)
    base = {
        "reply": limits["daily_reply"],
        "comment": limits["daily_comment"],
        "dm": limits["daily_dm"],
        "publish": limits["daily_publish"],
    }
    return {key: warmup_cap(db, account, value, now) for key, value in base.items()}


# 被平台拦过（验证码、限流、受限）之后的减量期：这几天里每种动作的每天上限打折，至少留 1（契约第 32 节）
RISK_COOLDOWN_DAYS = 3
RISK_COOLDOWN_FACTOR = 0.5


def risk_cooldown_until(account: PlatformAccount, now: datetime | None = None) -> datetime | None:
    """减量期到什么时候为止（UTC，不带时区）；不在减量期返回 None。从最近一次被拦的时间 risk_at 算起。"""
    if account.risk_at is None:
        return None
    if now is None:
        current = (datetime.now(CN_TZ) - timedelta(hours=8)).replace(tzinfo=None)
    elif now.tzinfo is None:
        current = now
    else:
        current = (now.astimezone(CN_TZ) - timedelta(hours=8)).replace(tzinfo=None)
    until = account.risk_at.replace(tzinfo=None) + timedelta(days=RISK_COOLDOWN_DAYS)
    return until if current < until else None


def warmup_cap(db: Session, account: PlatformAccount, value: int, now: datetime | None = None) -> int:
    """今天这种动作最多做几次：先按新号放量打折，账号刚被平台拦过的话再按减量期打折。"""
    capped = _warmup_only(db, account, value, now)
    if capped > 0 and risk_cooldown_until(account, now) is not None:
        capped = max(1, math.floor(capped * RISK_COOLDOWN_FACTOR))
    return capped


def _warmup_only(db: Session, account: PlatformAccount, value: int, now: datetime | None = None) -> int:
    """新号放量：按账号激活了几天给每日上限打折，不低于 warmup_floor。"""
    if value <= 0:
        return 0
    if account.warmup_from is None:
        return value
    settings = site.get(db, "limits")
    if now is None:
        today = datetime.now(CN_TZ)
    elif now.tzinfo is None:
        today = (now + timedelta(hours=8)).replace(tzinfo=CN_TZ)
    else:
        today = now.astimezone(CN_TZ)
    start = account.warmup_from + timedelta(hours=8)
    age_days = max(1, (today.date() - start.date()).days + 1)
    factor = 1.0
    for max_day, item_factor in settings.get("warmup") or []:
        if age_days <= int(max_day):
            factor = float(item_factor)
            break
    floor = int(settings.get("warmup_floor", 3))
    return min(value, max(floor, math.floor(value * factor)))


def used_today(db: Session, account: PlatformAccount, now: datetime | None = None) -> dict[str, int]:
    """读取账号今天已用发送量。"""
    period = today_period(now)
    return {key: usage_value(db, account.workspace_id, period, key, account.id) for key in CAP_KEYS}


def active_now(settings: dict[str, Any] | None, now: datetime | None = None) -> bool:
    """判断北京时间 now 是否处于工作区活跃时段内；支持跨夜。"""
    settings = settings or {}
    current = _cn_datetime(now)
    start = _parse_minutes(str(settings.get("active_start") or "09:00"))
    end = _parse_minutes(str(settings.get("active_end") or "22:30"))
    minute = current.hour * 60 + current.minute
    if start <= end:
        return start <= minute <= end
    return minute >= start or minute <= end


def allowed_account_ids(db: Session, workspace_id: int, runtime: str = consts.RUNTIME_LOCAL) -> set[int]:
    """能调度的账号。本地账号不限数量（跑在商家自己的电脑上）；云端按订阅执行位，降档后按 id 升序保留前 N 个。"""
    rows = db.scalars(
        select(PlatformAccount.id).where(
            PlatformAccount.workspace_id == workspace_id,
            PlatformAccount.runtime == runtime,
            PlatformAccount.state != consts.ACCOUNT_REMOVED,
        ).order_by(PlatformAccount.id)
    ).all()
    if runtime == consts.RUNTIME_LOCAL:
        return set(rows)
    sub = db.scalar(select(WorkspaceSubscription).where(WorkspaceSubscription.workspace_id == workspace_id))
    return set(rows[:int(getattr(sub, "cloud_seats", 0) or 0)])


def is_seat_allowed(db: Session, account: PlatformAccount) -> bool:
    """这个账号是否在当前订阅执行位内。"""
    return account.id in allowed_account_ids(db, account.workspace_id, account.runtime)


def dispatch_capacity(db: Session, account: PlatformAccount, kind: str, now: datetime | None = None) -> int:
    """返回账号今天这种触达的剩余额度。"""
    metric = _metric_for_kind(kind)
    caps = caps_today(db, account, now)
    used = used_today(db, account, now)
    return max(0, int(caps[metric]) - int(used[metric]))


def can_dispatch_account(
    db: Session,
    account: PlatformAccount,
    kind: str,
    *,
    workspace_settings: dict[str, Any] | None,
    now: datetime,
    daily: bool = True,
) -> bool:
    """发送节奏总开关：活跃账号、执行位、活跃时段、间隔、当日上限全部满足才允许发。daily=False 时不看当日上限。"""
    if account.state != consts.ACCOUNT_ACTIVE or not is_seat_allowed(db, account):
        return False
    if not active_now(workspace_settings, now):
        return False
    if account.next_action_at is not None and account.next_action_at > now:
        return False
    if daily and dispatch_capacity(db, account, kind, now) <= 0:
        return False
    return not has_open_write_job(db, account.id)


def has_open_write_job(db: Session, account_id: int) -> bool:
    """账号是否已有排队或执行中的写任务。"""
    return bool(
        db.scalar(
            select(Job.id).where(
                Job.account_id == account_id,
                Job.kind.in_(consts.WRITE_KINDS),
                Job.status.in_([consts.JOB_QUEUED, consts.JOB_LEASED]),
            ).limit(1)
        )
    )


def read_jobs_in_last_hour(db: Session, account_id: int, now: datetime) -> int:
    """统计账号最近一小时创建的读任务数量。"""
    return db.scalar(
        select(Job.id).where(
            Job.account_id == account_id,
            Job.kind.in_(consts.READ_KINDS),
            Job.created_at >= now - timedelta(hours=1),
        ).limit(1000)
    ) and len(
        db.scalars(
            select(Job.id).where(
                Job.account_id == account_id,
                Job.kind.in_(consts.READ_KINDS),
                Job.created_at >= now - timedelta(hours=1),
            )
        ).all()
    ) or 0


def read_limit(db: Session, account: PlatformAccount) -> int:
    """账号每小时读任务上限。"""
    return int(effective_limits(db, account).get("read_per_hour", 0) or 0)


def _metric_for_kind(kind: str) -> str:
    if kind == consts.ACTION_KIND_REPLY:
        return "reply"
    if kind == consts.ACTION_KIND_COMMENT:
        return "comment"
    if kind == consts.KIND_PUBLISH:
        return "publish"
    return "dm"


def _cn_datetime(now: datetime | None) -> datetime:
    if now is None:
        return datetime.now(CN_TZ)
    if now.tzinfo is None:
        return (now + timedelta(hours=8)).replace(tzinfo=CN_TZ)
    return now.astimezone(CN_TZ)


def _parse_minutes(value: str) -> int:
    hour, minute = value.split(":", 1)
    return max(0, min(23, int(hour))) * 60 + max(0, min(59, int(minute)))


# 北京时间每个小时发多少的相对权重：深夜很少，午饭和晚上八到十点最多（短视频平台的活跃规律）
HOUR_WEIGHTS = (
    0.25, 0.15, 0.1, 0.1, 0.1, 0.15,  # 0–5 点
    0.3, 0.6, 0.8, 0.9, 1.0, 1.1,  # 6–11 点
    1.3, 1.2, 0.9, 0.9, 0.9, 1.0,  # 12–17 点
    1.1, 1.3, 1.5, 1.5, 1.2, 0.7,  # 18–23 点
)
_SLICE_MIN = 10


def paced_gap_s(
    db: Session,
    account: PlatformAccount,
    kind: str,
    *,
    workspace_settings: dict[str, Any] | None,
    now: datetime,
    rng: Any,
    daily: bool = True,
) -> int:
    """发完这一条，隔多久再发下一条。

    有每日上限的触达：把今天还剩的条数按小时权重摊到今天剩下的活跃时段里，高峰发得密、深夜发得稀，
    一天下来接近上限而不是一早就用完；再加 ±25% 的抖动，不低于账号的最短间隔。
    没有上限的（回复自己作品下的评论）照旧在最短和最长间隔之间随机。
    """
    limits = effective_limits(db, account)
    low, high = int(limits["min_gap_s"]), max(int(limits["min_gap_s"]), int(limits["max_gap_s"]))
    if not daily:
        return rng.randint(low, high)
    left = dispatch_capacity(db, account, kind, now) - 1  # 这一条已经派出去了
    if left <= 0:
        return rng.randint(low, high)
    current = _cn_datetime(now)
    midnight = current.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)
    weighted = 0.0
    moment = current
    while moment < midnight:
        step = min(timedelta(minutes=_SLICE_MIN), midnight - moment)
        if active_now(workspace_settings, moment):
            weighted += step.total_seconds() * HOUR_WEIGHTS[moment.hour]
        moment += step
    weight_now = HOUR_WEIGHTS[current.hour]
    if weighted <= 0 or weight_now <= 0:
        return rng.randint(low, high)
    ideal = weighted / left / weight_now
    return max(low, int(ideal * rng.uniform(0.75, 1.25)))
