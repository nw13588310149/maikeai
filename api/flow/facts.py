"""助手每轮交给模型的事实摘要（契约第 25.2 节「自由提问只能依据当前工作区的真实数据」）。

每个数都取自对应接口用的同一个函数，不另算一套：团队和岗位状态 = `GET /team`（team_out），
战报 = `GET /report`、`GET /report/recent`（day_report、recent_reports），内容各栏 = `GET /contents/counts`（counts），
待确认回复 = 团队面板里获客岗位数的那一个，账号和脉客助手 = `GET /accounts`、`GET /runners` 的状态字段，
额度 = aiquota，订阅 = `GET /workspace` 里的那一份。
序列化之后有字数上限（consts.FACTS_MAX_CHARS），超了先砍明细，再砍列表，保证总能放进提示词。
"""

from __future__ import annotations

import json
from datetime import timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..content.report import day_report, recent_reports
from ..content.service import counts as content_counts
from ..core import site
from ..core.db import utcnow
from ..core.util import iso
from ..mk import aiquota
from ..mk import consts as mk_consts
from ..mk.models import OutreachAction, PlatformAccount, Runner
from ..mk.utils import is_runner_online
from ..models import Plan
from ..workspaces.service import is_active, subscription_of
from . import consts
from .models import ChatMessage, Workflow, WorkflowRevision
from .team import team_out
from .workflow import read_definition, stage_map

# 摘要里的白名单设置项（契约第 14.2 节）；profile 的几项已经在 brief 里，这里不重复
SETTING_PATHS: tuple[str, ...] = (
    "plan.topics_per_week",
    "plan.pillars",
    "plan.ref_keywords",
    "plan.ref_accounts",
    "create.formats",
    "create.use_assets",
    "create.images_per_post",
    "create.video_seconds",
    "create.voice",
    "create.ai_video_per_week",
    "review.mode",
    "publish.account_ids",
    "publish.slots",
    "publish.per_day",
    "engage.enabled",
    "engage.keywords",
    "engage.benchmarks",
    "engage.actions",
    "engage.min_score",
    "engage.comment_keywords",
    "engage.max_comments",
    "engage.max_items",
    "engage.comment_max_age_days",
    "engage.ai_filter",
    "engage.scout_reply",
    "engage.reply_cta",
    "engage.reply_image_id",
    "engage.nurture_enabled",
    "engage.nurture_actions",
    "engage.engage_time_range",
    "engage.engage_date_from",
    "engage.engage_date_to",
    "engage.engage_order",
)
_LIST_CAP = 10


def _settings(definition: dict[str, Any]) -> dict[str, Any]:
    stages = stage_map(definition)
    out: dict[str, Any] = {}
    for path in SETTING_PATHS:
        stage, key = path.split(".", 1)
        if key in stages.get(stage, {}):
            out[path] = stages[stage][key]
    return out


def _report(row: dict[str, Any]) -> dict[str, Any]:
    keys = ("day", "produced", "published", "replies", "leads", "qualified", "won", "saved_minutes", "top_content")
    return {key: row[key] for key in keys if key in row}


def last_change(db: Session, workspace_id: int, session_id: int) -> dict[str, Any] | None:
    """这条对话里最近一次生效的修改（消息里最后一张带版本号的 change 卡片），「再多一条」「改回去」靠它接上文。"""
    rows = db.scalars(select(ChatMessage.cards).where(ChatMessage.session_id == session_id, ChatMessage.role == consts.ROLE_ASSISTANT).order_by(ChatMessage.id.desc()).limit(20)).all()
    revision_no = next((card.get("revision") for cards in rows for card in reversed(cards or []) if isinstance(card, dict) and card.get("type") == consts.CARD_CHANGE and card.get("revision")), None)
    if revision_no is None:
        return None
    workflow_id = db.scalar(select(Workflow.id).where(Workflow.workspace_id == workspace_id))
    row = db.scalar(select(WorkflowRevision).where(WorkflowRevision.workflow_id == workflow_id, WorkflowRevision.revision == int(revision_no)))
    if row is None:
        return None
    return {"revision": row.revision, "summary": row.summary, "ops": row.ops or [], "source": row.source}


def facts_summary(db: Session, workspace: Any, *, session_id: int | None = None, max_chars: int = consts.FACTS_MAX_CHARS) -> dict[str, Any]:
    """组装事实摘要（JSON 对象）。没搭团队、没订阅、没账号时对应的项如实给空或 none，不编。"""
    now = utcnow()
    workflow = db.scalar(select(Workflow).where(Workflow.workspace_id == workspace.id))
    team = team_out(db, workspace, now)
    facts: dict[str, Any] = {
        "team": {
            "status": team.get("workflow_status"),
            "revision": team.get("revision"),
            "roles": [{"key": role["key"], "name": role["name"], "state": role["state"], "status_line": role["status_line"]} for role in team.get("roles") or ()],
        },
        "settings": _settings(read_definition(db, workspace.id, workflow.definition)) if workflow else {},
    }

    today = (now + timedelta(hours=8)).date().isoformat()
    facts["today"] = _report(day_report(db, workspace.id, today))
    week = recent_reports(db, workspace.id, 7)
    facts["last_7_days"] = {
        "from": week[0]["day"] if week else today,
        "to": today,
        **{key: sum(int(row.get(key) or 0) for row in week) for key in ("produced", "published", "replies", "leads", "saved_minutes")},
        "by_day": [{key: row.get(key) for key in ("day", "produced", "published", "replies", "leads")} for row in week],
    }

    board = content_counts(db, workspace.id)
    drafts = int(db.scalar(select(func.count()).select_from(OutreachAction).where(OutreachAction.workspace_id == workspace.id, OutreachAction.state == mk_consts.ACTION_DRAFT)) or 0)
    facts["pending"] = {"review": board.get("review", 0), "problems": board.get("problem", 0), "producing": board.get("producing", 0), "reply_drafts": drafts}

    accounts = db.scalars(select(PlatformAccount).where(PlatformAccount.workspace_id == workspace.id, PlatformAccount.state != mk_consts.ACCOUNT_REMOVED).order_by(PlatformAccount.id)).all()
    facts["accounts"] = [
        {
            "id": account.id,
            "platform": account.platform,
            "nickname": account.nickname or account.label or "",
            "state": account.state,
            "runner_online": is_runner_online(db.get(Runner, account.runner_id)) if account.runner_id else False,
        }
        for account in accounts
    ]
    runners = db.scalars(select(Runner).where(Runner.workspace_id == workspace.id, Runner.revoked_at.is_(None)).order_by(Runner.id)).all()
    facts["runners"] = [{"name": runner.name, "online": is_runner_online(runner)} for runner in runners]

    sub = subscription_of(db, workspace.id)
    if sub is None:
        facts["subscription"] = None
        facts["ai_units"] = None
    else:
        plan = db.get(Plan, sub.plan_id) if sub.plan_id else None
        local_expire = sub.expire_at + timedelta(hours=8)
        facts["subscription"] = {"active": is_active(sub), "plan": plan.name if plan else "", "expire_at": local_expire.date().isoformat()}
        facts["ai_units"] = {"left": aiquota.remaining(db, workspace.id, now), "total": aiquota.quota(db, workspace.id), "used": aiquota.used(db, workspace.id, now)}
    facts["risk_notice"] = str(site.get(db, "risk").get("notice") or "")
    facts["now"] = iso(now)
    if session_id is not None:
        facts["last_change"] = last_change(db, workspace.id, session_id)
    return fit_facts(facts, max_chars)


def _size(value: Any) -> int:
    return len(json.dumps(value, ensure_ascii=False, default=str, separators=(",", ":")))


def fit_facts(facts: dict[str, Any], max_chars: int) -> dict[str, Any]:
    """把摘要压到 max_chars 以内：先去每天的明细，再把账号、执行端截到前几个，再截长文字，最后从后往前整项去掉。"""
    out = json.loads(json.dumps(facts, ensure_ascii=False, default=str))
    if _size(out) <= max_chars:
        return out
    if isinstance(out.get("last_7_days"), dict):
        out["last_7_days"].pop("by_day", None)
    for key in ("accounts", "runners"):
        if isinstance(out.get(key), list) and len(out[key]) > _LIST_CAP:
            out[f"{key}_total"] = len(out[key])
            out[key] = out[key][:_LIST_CAP]
    if _size(out) <= max_chars:
        return out
    if isinstance(out.get("risk_notice"), str):
        out["risk_notice"] = out["risk_notice"][:200]
    settings = out.get("settings")
    if isinstance(settings, dict):
        for key, value in settings.items():
            if isinstance(value, list) and len(value) > _LIST_CAP:
                settings[key] = value[:_LIST_CAP]
    if _size(out) <= max_chars:
        return out
    order = ["now", "risk_notice", "runners", "accounts", "last_change", "settings", "last_7_days", "pending", "today", "team"]
    for key in order + [key for key in list(out) if key not in order]:
        out.pop(key, None)
        if _size(out) <= max_chars:
            break
    return out
