"""账号的 AI 授权、日常互动和活动记录（契约第 28 节）。

每日次数只存一处：`reply`、`comment`、`dm`、`publish` 沿用账号的 `limits`（daily_*），
其余动作存在 `PlatformAccount.grants` 里。`reply` 的 mode 就是 `Account.mode`。

下发任何互动或发布任务之前都走 `check`：总开关、账号状态、执行位、平台开关、授权、当天剩余、活跃时段。
其中「没授权、次数用完、总开关暂停」不下发并记一条 skipped 的活动，同一账号同一动作同一原因一天只记一条、累计次数；
其余条件（不在活跃时段、账号不正常）只是等，不记。
"""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core import site
from ..core.db import utcnow
from ..core.errors import AppError, Conflict
from ..core.util import iso
from ..models import Workspace
from . import consts, platforms
from . import usage as counters
from .limits import _parse_minutes, active_now, effective_limits, is_seat_allowed, warmup_cap
from .models import Activity, OutreachAction, PlatformAccount

# 契约第 28.1 节的表：默认每日、每日上限、默认开不开
DEFAULTS: dict[str, tuple[int, int, bool]] = {
    "browse": (20, 90, False),
    "like": (15, 60, False),
    "favorite": (5, 30, False),
    "follow": (3, 15, False),
    "comment": (5, 30, False),
    "reply": (30, 80, True),
    "dm": (0, 30, False),
    "publish": (3, 10, True),
}
LIMIT_KEY = {"reply": "daily_reply", "comment": "daily_comment", "dm": "daily_dm", "publish": "daily_publish"}

ROUTINE_DEFAULT = {"enabled": False, "topics": [], "windows": [], "session_minutes": 15, "sessions_per_day": 2}
TOPICS_MAX = 10
TOPIC_LEN = 20
_HHMM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")

# 这几种原因不下发并记 skipped
SKIP_PAUSED = "paused"
SKIP_NOT_GRANTED = "not_granted"
SKIP_DAILY = "daily_used"
RECORDED_SKIPS = (SKIP_PAUSED, SKIP_NOT_GRANTED, SKIP_DAILY)


def supported(platform: str) -> list[str]:
    """平台支持的动作（代码声明了的能力，不看开关）。"""
    declared = consts.PLATFORM_CAPABILITIES.get(platform, ())
    return [action for action in consts.ACTIONS if action in declared]


def grant_caps(db: Session, platform: str) -> dict[str, dict[str, int]]:
    """每个动作的 {max, default}。回复、评论、私信、发布跟着限额设置走，其余看站点设置 grant_caps。"""
    limits = site.get(db, "limits")
    max_values = {**site.DEFAULTS["limits"]["max"], **(limits.get("max") or {})}
    raw = site.get(db, "grant_caps") if "grant_caps" in site.DEFAULTS else {}
    raw = raw if isinstance(raw, dict) else {}
    override = {**(raw.get("*") or {}), **(raw.get(platform) or {})}
    from .limits import platform_defaults

    defaults = platform_defaults(limits, platform)
    out: dict[str, dict[str, int]] = {}
    for action in supported(platform):
        daily, cap, _ = DEFAULTS[action]
        if action in LIMIT_KEY:
            key = LIMIT_KEY[action]
            cap = int(max_values.get(key, cap))
            daily = int(defaults.get(key, daily))
        item = override.get(action) if isinstance(override.get(action), dict) else {}
        cap = int(item.get("max", cap))
        daily = min(int(item.get("default", daily)), cap)
        out[action] = {"max": cap, "default": daily}
    return out


def grants_of(db: Session, account: PlatformAccount) -> dict[str, dict[str, Any]]:
    stored = account.grants or {}
    caps = grant_caps(db, account.platform)
    limits = effective_limits(db, account) if any(action in LIMIT_KEY for action in caps) else {}
    out: dict[str, dict[str, Any]] = {}
    for action, cap in caps.items():
        item = stored.get(action) if isinstance(stored.get(action), dict) else {}
        enabled = bool(item.get("enabled", DEFAULTS[action][2]))
        if action in LIMIT_KEY:
            daily = int(limits.get(LIMIT_KEY[action], cap["default"]))
        else:
            daily = int(item.get("daily", cap["default"]))
        if action == "reply":
            mode = account.mode
        elif action in consts.TEXT_ACTIONS:
            mode = item.get("mode") or consts.MODE_REVIEW
        else:
            mode = None
        out[action] = {"enabled": enabled, "daily": daily, "mode": mode, "granted_at": item.get("granted_at")}
        if action == "reply" and "inbox" in consts.PLATFORM_CAPABILITIES.get(account.platform, ()):
            out[action]["inbox"] = item.get("inbox") is True
    return out


def set_grants(db: Session, account: PlatformAccount, patch: dict[str, Any], risk_ack: bool) -> None:
    """改授权。只改提交了的动作；打开一个从没开过的动作要 risk_ack。"""
    caps = grant_caps(db, account.platform)
    current = grants_of(db, account)
    stored = {key: dict(value) for key, value in (account.grants or {}).items() if isinstance(value, dict)}
    limits = dict(account.limits or {})
    now = iso(utcnow())
    for action, change in patch.items():
        if action not in caps:
            raise AppError(f"这个平台不支持「{action}」", code="bad_params")
        if not isinstance(change, dict):
            raise AppError("授权格式不正确", code="bad_params")
        item = stored.setdefault(action, {})
        if "enabled" in change and change["enabled"] is not None:
            enabled = bool(change["enabled"])
            if enabled and not current[action]["enabled"] and not current[action]["granted_at"] and not risk_ack:
                raise Conflict("打开前请先确认风险说明", code="risk_ack_required")
            if enabled and not current[action]["enabled"]:
                item["granted_at"] = now
            item["enabled"] = enabled
        if "daily" in change and change["daily"] is not None:
            daily = change["daily"]
            if isinstance(daily, bool) or not isinstance(daily, int) or daily < 0 or daily > caps[action]["max"]:
                raise AppError(f"每天最多 {caps[action]['max']}", code="bad_params")
            if action in LIMIT_KEY:
                limits[LIMIT_KEY[action]] = daily
            else:
                item["daily"] = daily
        if "mode" in change and change["mode"] is not None:
            mode = change["mode"]
            if action not in consts.TEXT_ACTIONS or mode not in (consts.MODE_REVIEW, consts.MODE_AUTO):
                raise AppError("这个动作没有发送方式可选", code="bad_params")
            if action == "reply":
                account.mode = mode
            else:
                item["mode"] = mode
        if "inbox" in change and change["inbox"] is not None:
            if action != "reply" or "inbox" not in current[action]:
                raise AppError("这个平台还不能自动回复作品下的评论", code="bad_params")
            item["inbox"] = bool(change["inbox"])
    account.grants = {key: value for key, value in stored.items() if value}
    account.limits = limits or None
    if not grants_of(db, account).get("browse", {}).get("enabled"):
        routine_stop(account)


def routine_of(account: PlatformAccount) -> dict[str, Any]:
    stored = account.routine if isinstance(account.routine, dict) else {}
    return {**ROUTINE_DEFAULT, **{key: stored[key] for key in ROUTINE_DEFAULT if key in stored}}


def routine_stop(account: PlatformAccount) -> None:
    """风控、登录失效、取消浏览授权时停掉日常互动，要商家手动再开。"""
    routine = routine_of(account)
    if routine["enabled"]:
        account.routine = {**routine, "enabled": False}


def set_routine(db: Session, account: PlatformAccount, workspace: Workspace, patch: dict[str, Any]) -> None:
    routine = routine_of(account)
    if patch.get("topics") is not None:
        topics = patch["topics"]
        if not isinstance(topics, list) or len(topics) > TOPICS_MAX:
            raise AppError(f"话题最多 {TOPICS_MAX} 个", code="bad_params")
        cleaned: list[str] = []
        for topic in topics:
            text = str(topic or "").strip()
            if not text:
                continue
            if len(text) > TOPIC_LEN:
                raise AppError(f"每个话题 {TOPIC_LEN} 字以内", code="bad_params")
            if text not in cleaned:
                cleaned.append(text)
        routine["topics"] = cleaned
    if patch.get("windows") is not None:
        routine["windows"] = _check_windows(patch["windows"], workspace.settings or {})
    for key, low, high in (("session_minutes", 5, 30), ("sessions_per_day", 1, 4)):
        if patch.get(key) is not None:
            value = patch[key]
            if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
                raise AppError(f"{key} 要在 {low} 到 {high} 之间", code="bad_params")
            routine[key] = value
    if patch.get("enabled") is not None:
        routine["enabled"] = bool(patch["enabled"])
    if routine["enabled"]:
        if not grants_of(db, account).get("browse", {}).get("enabled"):
            raise AppError("先打开「浏览」的授权", code="grant_required")
        if not routine["windows"]:
            raise AppError("至少设一个时间段", code="bad_params")
    account.routine = routine


def _check_windows(windows: Any, settings: dict) -> list[dict[str, str]]:
    if not isinstance(windows, list) or not 1 <= len(windows) <= 3:
        raise AppError("时间段要设 1 到 3 段", code="bad_params")
    start = _parse_minutes(str(settings.get("active_start") or "09:00"))
    end = _parse_minutes(str(settings.get("active_end") or "22:30"))
    out = []
    for window in windows:
        if not isinstance(window, dict) or not _HHMM.match(str(window.get("start"))) or not _HHMM.match(str(window.get("end"))):
            raise AppError("时间段格式是 HH:MM", code="bad_params")
        a = _parse_minutes(window["start"])
        b = _parse_minutes(window["end"])
        if a >= b:
            raise AppError("时间段的开始要早于结束", code="bad_params")
        inside = start <= a and b <= end if start <= end else (a >= start or b <= end) and not (a < start and b > end)
        if not inside:
            raise AppError("时间段要落在你设的活跃时段之内", code="bad_params")
        out.append({"start": window["start"], "end": window["end"]})
    return out


def daily_cap(db: Session, account: PlatformAccount, action: str, now: datetime | None = None) -> int:
    """今天这个动作最多做几次（browse 是分钟），新号前几天打折。"""
    grant = grants_of(db, account).get(action)
    if not grant:
        return 0
    return warmup_cap(db, account, int(grant["daily"]), now)


def used_today(db: Session, account: PlatformAccount, action: str, now: datetime | None = None) -> int:
    return counters.read(db, account.workspace_id, action, account_id=account.id, now=now)


def remaining(db: Session, account: PlatformAccount, action: str, now: datetime | None = None) -> int:
    return max(0, daily_cap(db, account, action, now) - used_today(db, account, action, now))


def gate_reason(db: Session, account: PlatformAccount, action: str) -> tuple[str, str] | None:
    """入队时的兜底：总开关和授权。返回（原因代码，给人看的话），没问题返回 None。"""
    if action != "publish":
        workspace = db.get(Workspace, account.workspace_id)
        if workspace is not None and workspace.automation_paused_at is not None:
            return SKIP_PAUSED, "总开关已暂停"
    grant = grants_of(db, account).get(action)
    if not grant or not grant["enabled"]:
        return SKIP_NOT_GRANTED, "这个动作没有授权"
    return None


def check(
    db: Session,
    account: PlatformAccount,
    action: str,
    *,
    now: datetime | None = None,
    workspace: Workspace | None = None,
    daily: bool = True,
) -> tuple[str, str] | None:
    """下发前的统一检查。返回（原因代码，给人看的话），可以下发返回 None。daily=False 时不看当天次数（回复我作品下的评论不设上限）。"""
    now = now or utcnow()
    workspace = workspace or db.get(Workspace, account.workspace_id)
    if action != "publish" and workspace is not None and workspace.automation_paused_at is not None:
        return SKIP_PAUSED, "总开关已暂停"
    if account.state != consts.ACCOUNT_ACTIVE:
        return "account_state", "账号不在正常状态"
    if not is_seat_allowed(db, account):
        return "seat", "超出套餐的账号数"
    if not platforms.has_capability(db, account.platform, action):
        return "platform_closed", "平台暂未开放这个动作"
    grant = grants_of(db, account).get(action)
    if not grant or not grant["enabled"]:
        return SKIP_NOT_GRANTED, "这个动作没有授权"
    if daily and remaining(db, account, action, now) <= 0:
        return SKIP_DAILY, "今天的次数用完了"
    if not active_now(workspace.settings if workspace else None, now):
        return "inactive_hours", "不在活跃时段"
    if action != "browse" and account.next_action_at is not None and account.next_action_at > now:
        return "gap", "离上一次动作太近"
    return None


def check_and_record(
    db: Session,
    account: PlatformAccount,
    action: str,
    *,
    now: datetime | None = None,
    workspace: Workspace | None = None,
    daily: bool = True,
) -> bool:
    """check 的便捷版：不能下发时按需记 skipped，返回能不能下发。"""
    reason = check(db, account, action, now=now, workspace=workspace, daily=daily)
    if reason is None:
        return True
    if reason[0] in RECORDED_SKIPS:
        record_skip(db, account, action, reason[0], reason[1], now=now)
    return False


def record_skip(db: Session, account: PlatformAccount, action: str, code: str, text: str, *, now: datetime | None = None) -> None:
    key = f"skip:{account.id}:{action}:{code}:{counters.day_period(now)}"
    row = db.scalar(select(Activity).where(Activity.dedupe_key == key))
    if row is not None:
        row.repeat = int(row.repeat or 1) + 1
        row.error = f"{text}（今天第 {row.repeat} 次）"
        return
    db.add(
        Activity(
            workspace_id=account.workspace_id,
            account_id=account.id,
            platform=account.platform,
            action=action,
            state=consts.ACTIVITY_SKIPPED,
            error=text,
            dedupe_key=key,
            created_at=now or utcnow(),
        )
    )
    db.flush()


def add_activity(db: Session, account_id: int, workspace_id: int, platform: str, action: str, state: str, **fields: Any) -> Activity:
    row = Activity(workspace_id=workspace_id, account_id=account_id, platform=platform, action=action, state=state, **fields)
    db.add(row)
    db.flush()
    return row


def action_activity_key(action_id: int) -> str:
    return f"action:{action_id}"


def sync_action_activity(db: Session, action: OutreachAction, state: str | None) -> None:
    """触达动作的留痕跟着动作走：state=None 表示去掉（草稿被选了不发）。"""
    key = action_activity_key(action.id)
    row = db.scalar(select(Activity).where(Activity.dedupe_key == key))
    if state is None:
        if row is not None:
            db.delete(row)
        return
    target = action.target if isinstance(action.target, dict) else None
    if row is None:
        row = Activity(
            workspace_id=action.workspace_id,
            account_id=action.account_id,
            platform=action.platform,
            action=action.kind,
            state=state,
            target=_activity_target(target, action) if target or action.target_name else None,
            reason=(target or {}).get("reason"),
            dedupe_key=key,
        )
        db.add(row)
    row.state = state
    row.text = action.text
    row.error = action.error if state == consts.ACTIVITY_FAILED else None
    row.artifact_id = action.artifact_id
    row.job_id = action.job_id
    db.flush()


def _activity_target(target: dict | None, action: OutreachAction) -> dict[str, str]:
    target = target or {}
    return {
        "kind": "post" if target.get("url") else "user",
        "title": str(target.get("title") or ""),
        "author": str(target.get("author") or action.target_name or ""),
        "url": str(target.get("url") or ""),
    }


def activity_out(row: Activity) -> dict[str, Any]:
    return {
        "id": row.id,
        "account_id": row.account_id,
        "platform": row.platform,
        "action": row.action,
        "state": row.state,
        "target": row.target,
        "text": row.text,
        "reason": row.reason,
        "artifact_id": row.artifact_id,
        "session_id": row.session_id,
        "error": row.error,
        "created_at": iso(row.created_at),
    }


def today_counts(db: Session, workspace_id: int, now: datetime | None = None) -> dict[str, int]:
    """工作区今天各动作做了多少（所有账号加起来）。"""
    ids = db.scalars(select(PlatformAccount.id).where(PlatformAccount.workspace_id == workspace_id)).all()
    out: dict[str, int] = {}
    for action in consts.ACTIONS:
        out[action] = sum(counters.read(db, workspace_id, action, account_id=account_id, now=now) for account_id in ids)
    return out
