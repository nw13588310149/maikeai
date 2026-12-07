"""团队面板（`GET /team`，契约第 15.4 节）：五个岗位各自的状态，每一句话、每个数字都由库里的记录拼出来。"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..content.stats import team_stats
from ..core.db import utcnow
from ..mk import consts as mk_consts
from ..mk.models import OutreachAction, Runner
from ..mk.usage import read as read_usage
from ..mk.utils import is_runner_online
from . import consts
from .engage import engage_accounts
from .models import Topic, Workflow
from .topics import today_beijing
from .workflow import read_definition, stage_map
from .nodes import ROLE_ORDER, SYSTEM_NODES, system_nodes

PAUSED_LINE = "团队已暂停，恢复后接着干"
WEEKDAYS = ("周一", "周二", "周三", "周四", "周五", "周六", "周日")
# 没搭建时的取值。契约第 15.4 节没有写这种情况，前端的类型里有（`workflow_status: 'none'`）
WORKFLOW_NONE = "none"


def _when(value: datetime, now: datetime) -> str:
    """把一个 UTC 时间说成北京时间的「今天 20:00」「明天 12:00」「12月5日 20:00」。"""
    local = value + timedelta(hours=8)
    days = (local.date() - (now + timedelta(hours=8)).date()).days
    day = {0: "今天", 1: "明天", 2: "后天"}.get(days, f"{local.month}月{local.day}日")
    return f"{day} {local:%H:%M}"


def _role(key: str, name: str, state: str, status_line: str, today: list[dict[str, Any]], config: dict[str, Any], *, next_: dict[str, Any] | None = None, blocker: dict[str, str] | None = None) -> dict[str, Any]:
    return {"key": key, "name": name, "state": state, "status_line": status_line, "today": today, "next": next_, "blocker": blocker, "config": config}


def _flow_order(role: str, custom: list[dict[str, Any]]) -> list[str]:
    ids = [node["id"] for node in SYSTEM_NODES[role]]
    ordered: list[str] = []
    used: set[str] = set()
    def place(node_id: str) -> None:
        if node_id in used:
            return
        used.add(node_id)
        ordered.append(node_id)
        for node in reversed(custom):
            if node.get("after") == node_id:
                place(node["id"])
    for node in reversed(custom):
        if node.get("after") == "":
            place(node["id"])
    for node_id in ids:
        place(node_id)
    for node in custom:
        place(node["id"])
    return ordered


def _flow_out(definition: dict[str, Any], paused: bool, states: dict[str, str]) -> dict[str, Any]:
    stages = stage_map(definition)
    role_stage = {"planner": "plan", "creator": "create", "reviewer": "review", "publisher": "publish", "engager": "engage"}
    result = {}
    for role in ROLE_ORDER:
        stage = stages[role_stage[role]]
        role_state = states.get(role, consts.ROLE_IDLE)
        nodes = []
        for base in system_nodes(role):
            enabled = True
            if base["toggle"]:
                enabled = stage.get(base["toggle"]["path"].split(".", 1)[1]) == base["toggle"]["on"]
            nodes.append({**base, "system": True, "enabled": enabled, "instruction": None, "state": "off" if paused or role_state == consts.ROLE_OFF or not enabled else "idle", "state_line": None})
        custom = definition.get("flows", {}).get(role, {}).get("custom", [])
        for node in custom:
            nodes.append({"id": node["id"], "name": node["name"], "description": "按你的补充要求执行。", "type": "custom", "system": False, "enabled": bool(node["enabled"]), "locked": False, "lock_reason": None, "toggle": None, "params": [], "instruction": node["instruction"], "state": "off" if paused or role_state == consts.ROLE_OFF or not node["enabled"] else "idle", "state_line": None})
        by_id = {node["id"]: node for node in nodes}
        result[role] = {"role": role, "nodes": [by_id[node_id] for node_id in _flow_order(role, custom) if node_id in by_id]}
    return result


def team_out(db: Session, workspace: Any, now: datetime | None = None) -> dict[str, Any]:
    workflow = db.scalar(select(Workflow).where(Workflow.workspace_id == workspace.id))
    if workflow is None:
        return {"workflow_status": WORKFLOW_NONE, "revision": 0, "roles": [], "flows": {}}
    now = now or utcnow()
    stages = stage_map(read_definition(db, workspace.id, workflow.definition))
    stats = team_stats(db, workspace.id, now)
    paused = workflow.status != consts.WORKFLOW_ACTIVE
    names = {key: name for key, name, _stage in consts.ROLES}

    # 策划：数的是今天起七天内的选题（跳过的不算），下一步是最近一个还没用掉的
    today = today_beijing(now)
    week_end = today + timedelta(days=consts.PLAN_WINDOW_DAYS - 1)
    topics = db.scalars(
        select(Topic)
        .where(Topic.workspace_id == workspace.id, Topic.planned_date >= today.isoformat(), Topic.planned_date <= week_end.isoformat(), Topic.status != consts.TOPIC_SKIPPED)
        .order_by(Topic.planned_date, Topic.id)
    ).all()
    upcoming = next((topic for topic in topics if topic.status == consts.TOPIC_PLANNED), None)
    if upcoming is not None:
        weekday = WEEKDAYS[datetime.strptime(upcoming.planned_date, "%Y-%m-%d").weekday()]
        plan_line = f"本周排了 {len(topics)} 个选题，下一个是{weekday}的《{upcoming.title}》"
    else:
        plan_line = f"本周排了 {len(topics)} 个选题，后面的还没排"
    planner = _role(
        consts.ROLE_PLANNER, names[consts.ROLE_PLANNER], consts.ROLE_OFF if paused else consts.ROLE_IDLE, PAUSED_LINE if paused else plan_line,
        [{"label": "本周选题", "value": len(topics)}, {"label": "已做成内容", "value": sum(1 for topic in topics if topic.status == consts.TOPIC_USED)}],
        stages[consts.STAGE_PLAN],
        # 选题只有日期没有钟点，按当天北京时间 9 点给
        next_={"label": f"《{upcoming.title}》", "at": f"{upcoming.planned_date}T01:00:00Z"} if upcoming is not None else None,
    )

    producing = stats["producing"]
    if producing:
        create_state, create_line = consts.ROLE_WORKING, f"正在做 {producing} 条内容"
    elif stats["produced_today"]:
        create_state, create_line = consts.ROLE_IDLE, f"今天做好了 {stats['produced_today']} 条，等下一个选题"
    else:
        create_state, create_line = consts.ROLE_IDLE, "手上的内容都做完了"
    creator = _role(
        consts.ROLE_CREATOR, names[consts.ROLE_CREATOR], create_state, create_line,
        [{"label": "今天做好", "value": stats["produced_today"]}, {"label": "制作中", "value": producing}],
        stages[consts.STAGE_CREATE],
    )

    waiting = stats["review_waiting"]
    if stages[consts.STAGE_REVIEW].get("mode") == consts.REVIEW_AUTO:
        review_state, review_line = consts.ROLE_OFF, "已改成自动发布，做好的内容不用你确认"
    elif waiting:
        review_state, review_line = consts.ROLE_WAITING, f"有 {waiting} 条内容等你拍板"
    else:
        review_state, review_line = consts.ROLE_IDLE, "没有要你确认的内容"
    reviewer = _role(consts.ROLE_REVIEWER, names[consts.ROLE_REVIEWER], review_state, review_line, [{"label": "等你确认", "value": waiting}], stages[consts.STAGE_REVIEW])

    # 发布：看的是有效的发布账号（契约第 22.1 节），一个都没有就是缺条件
    usable = stats["accounts_ready"]
    upcoming_pub = stats["next_publication"]
    publish_blocker = None
    if paused:
        publish_state, publish_line = consts.ROLE_OFF, PAUSED_LINE
    elif not usable:
        publish_state, publish_line = consts.ROLE_BLOCKED, "还没有能发内容的账号，接上一个就能开始发"
    elif upcoming_pub:
        scheduled = datetime.fromisoformat(upcoming_pub["scheduled_at"].replace("Z", "+00:00")).replace(tzinfo=None)
        account = f"「{upcoming_pub['account_name']}」" if upcoming_pub["account_name"] else ""
        publish_state = consts.ROLE_WORKING if stats["publishing"] else consts.ROLE_IDLE
        publish_line = f"下一条{_when(scheduled, now)}发到{mk_consts.PLATFORM_NAMES.get(upcoming_pub['platform'], upcoming_pub['platform'])}{account}"
    else:
        slots = "、".join(stages[consts.STAGE_PUBLISH].get("slots") or ())
        publish_state, publish_line = consts.ROLE_IDLE, f"已接 {usable} 个账号，确认过的内容会按 {slots} 排期"
    if not usable:
        publish_blocker = {"text": "还没有连接发布账号", "cta_label": "去连接", "cta_path": "/accounts?connect=1"}
    publisher = _role(
        consts.ROLE_PUBLISHER, names[consts.ROLE_PUBLISHER], publish_state, publish_line,
        [{"label": "今天已发", "value": stats["published_today"]}, {"label": "已排期", "value": stats["scheduled_pending"]}],
        stages[consts.STAGE_PUBLISH],
        next_={"label": upcoming_pub["title"], "at": upcoming_pub["scheduled_at"]} if upcoming_pub else None,
        blocker=publish_blocker,
    )

    # 获客：账号用同一套解析结果；执行端在不在线看心跳时间，不是只看有没有被移除
    engage = stages[consts.STAGE_ENGAGE]
    leads_today = read_usage(db, workspace.id, "leads", now=now)
    drafts = int(db.scalar(select(func.count()).select_from(OutreachAction).where(OutreachAction.workspace_id == workspace.id, OutreachAction.state == mk_consts.ACTION_DRAFT)) or 0)
    engage_blocker = None
    if not engage.get("enabled"):
        engage_state, engage_line = consts.ROLE_OFF, "还没打开。打开后会在相关内容的评论区找有需要的人"
    elif paused:
        engage_state, engage_line = consts.ROLE_OFF, PAUSED_LINE
    else:
        accounts = engage_accounts(db, workspace.id)
        runners = [db.get(Runner, account.runner_id) for account in accounts if account.runner_id]
        if not accounts:
            engage_state, engage_line = consts.ROLE_BLOCKED, "获客需要一个用途是「获客」或「都做」的账号"
            engage_blocker = {"text": "获客需要一个用途是「获客」或「都做」的账号", "cta_label": "去设置", "cta_path": "/accounts"}
        elif not any(is_runner_online(runner) for runner in runners):
            engage_state, engage_line = consts.ROLE_BLOCKED, "脉客助手不在线，电脑上打开它就能接着找客人"
            engage_blocker = {"text": "脉客助手不在线", "cta_label": "去看看", "cta_path": "/accounts?tab=runners"}
        elif drafts:
            engage_state, engage_line = consts.ROLE_WAITING, f"今天找到 {leads_today} 位可能的客人，有 {drafts} 条回复等你确认"
        else:
            engage_state, engage_line = consts.ROLE_WORKING, f"今天找到 {leads_today} 位可能的客人"
    engager = _role(
        consts.ROLE_ENGAGER, names[consts.ROLE_ENGAGER], engage_state, engage_line,
        [{"label": "今天新客人", "value": leads_today}, {"label": "待确认回复", "value": drafts}],
        engage, blocker=engage_blocker,
    )
    return {"workflow_status": workflow.status, "revision": workflow.revision, "roles": [planner, creator, reviewer, publisher, engager], "flows": _flow_out(read_definition(db, workspace.id, workflow.definition), paused, {"planner": planner["state"], "creator": creator["state"], "reviewer": reviewer["state"], "publisher": publisher["state"], "engager": engager["state"]})}
