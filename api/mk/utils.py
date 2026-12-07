"""营销域第一阶段共用的小工具与返回结构。"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..core.db import utcnow
from ..core.util import iso
from ..models import Workspace
from . import consts
from .models import Job, PlatformAccount, Runner, UsageCounter


def is_runner_online(runner: Runner | None) -> bool:
    """判断执行端是否在线。"""
    if runner is None or not runner.enabled or runner.revoked_at is not None or runner.last_seen_at is None:
        return False
    return runner.last_seen_at >= utcnow() - timedelta(seconds=consts.RUNNER_ONLINE_SECONDS)


def version_at_least(version: str | None, wanted: str) -> bool:
    """「0.4.0」这样的版本号够不够新；认不出的当不够。"""

    def parts(value: str) -> tuple[int, ...] | None:
        try:
            return tuple(int(part) for part in value.strip().lstrip("v").split("."))
        except ValueError:
            return None

    have = parts(version or "")
    need = parts(wanted)
    return have is not None and need is not None and have >= need


def owner_id_of(db: Session, workspace_id: int | None) -> int | None:
    """取工作区拥有者，用于站内信。"""
    if workspace_id is None:
        return None
    workspace = db.get(Workspace, workspace_id)
    return workspace.owner_id if workspace else None


def runner_row(db: Session, runner: Runner) -> dict[str, Any]:
    """商家端和后台共用的执行端行结构。"""
    accounts = db.scalar(
        select(func.count()).select_from(PlatformAccount).where(
            PlatformAccount.runner_id == runner.id,
            PlatformAccount.state != consts.ACCOUNT_REMOVED,
        )
    ) or 0
    return {
        "id": runner.id,
        "kind": runner.kind,
        "name": runner.name,
        "os": runner.os,
        "version": runner.version,
        "hostname": runner.hostname,
        "online": is_runner_online(runner),
        "last_seen_at": iso(runner.last_seen_at),
        "accounts": accounts,
        "enabled": runner.enabled,
        "capacity": runner.capacity,
        "created_at": iso(runner.created_at),
    }


def usage_value(db: Session, workspace_id: int, period: str, metric: str, account_id: int = 0) -> int:
    """读取用量计数，缺省为 0。"""
    return db.scalar(
        select(UsageCounter.value).where(
            UsageCounter.workspace_id == workspace_id,
            UsageCounter.account_id == account_id,
            UsageCounter.period == period,
            UsageCounter.metric == metric,
        )
    ) or 0


def job_row(job: Job) -> dict[str, Any]:
    """后台任务列表使用的任务结构。"""
    return {
        "id": job.id,
        "workspace_id": job.workspace_id,
        "account_id": job.account_id,
        "runner_id": job.runner_id,
        "kind": job.kind,
        "status": job.status,
        "priority": job.priority,
        "run_after": iso(job.run_after),
        "lease_seconds": job.lease_seconds,
        "leased_at": iso(job.leased_at),
        "lease_expires_at": iso(job.lease_expires_at),
        "attempts": job.attempts,
        "max_attempts": job.max_attempts,
        "error_code": job.error_code,
        "error": job.error,
        "ref_type": job.ref_type,
        "ref_id": job.ref_id,
        "dedupe_key": job.dedupe_key,
        "created_at": iso(job.created_at),
        "finished_at": iso(job.finished_at),
    }


def inbox_wanted(account: PlatformAccount) -> bool:
    """商家让 AI 自动回复这个账号作品下的新评论：「回复评论」开着，并且勾了「也回复我作品下的评论」。"""
    if "inbox" not in consts.PLATFORM_CAPABILITIES.get(account.platform, ()):
        return False
    item = (account.grants or {}).get("reply")
    item = item if isinstance(item, dict) else {}
    return item.get("inbox") is True and bool(item.get("enabled", True))


def surfaces_of(account: PlatformAccount) -> list[str]:
    """这个账号要登录哪几个面（契约第 30.1 节）：运营号登创作者后台，获客号、养号登普通用户看的网页版，都做的两个都登。

    运营号打开了自动回复作品下的评论时，也要登网页版：通知和回复评论都在网页版上。
    """
    out = list(consts.PURPOSE_SURFACES.get(account.purpose or consts.PURPOSE_BOTH, consts.PURPOSE_SURFACES[consts.PURPOSE_BOTH]))
    if "web" not in out and inbox_wanted(account):
        out.append("web")
    return out


def account_brief(account: PlatformAccount | None) -> dict[str, Any] | None:
    """任务下发时的账号结构。"""
    if account is None:
        return None
    return {
        "id": account.id,
        "platform": account.platform,
        "runtime": account.runtime,
        "proxy": None,
        "storage_state": None,
        "purpose": account.purpose or consts.PURPOSE_BOTH,
        "surfaces": surfaces_of(account),
    }
