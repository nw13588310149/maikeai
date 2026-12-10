"""工作流定义、白名单指令、版本和撤销。"""

from __future__ import annotations

import copy
import re
import secrets
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..core.db import utcnow
from ..core.errors import AppError, NotFound
from ..core.util import iso
from ..mk.models import PlatformAccount
from . import consts
from .engage import REPLY_CTA_MAX, valid_comment_age, valid_max_comments, valid_max_items, with_campaign_values
from .engage import benchmarks as engage_benchmarks
from .models import BrandProfile, Workflow, WorkflowRevision
from .nodes import CUSTOM_INSTRUCTION_MAX, CUSTOM_NAME_MAX, MAX_CUSTOM_NODES, ROLE_ORDER, SYSTEM_NODES, system_nodes
from .profile import PROFILE_KEYS, profile_snapshot

REF_KEYWORDS_MAX = 10
REF_ACCOUNTS_MAX = 10

def default_employees() -> list[dict[str, Any]]:
    """返回五个默认 AI 员工及其可观察节点。"""
    return [
        {"key": "planner", "name": "策划", "kind": "system", "enabled": True, "description": "研究客户问题，安排一周选题。", "nodes": [
            {"id": "brief", "name": "读取定位", "type": "context", "enabled": True, "config": {}},
            {"id": "research", "name": "整理客户问题", "type": "ai", "enabled": True, "config": {"temperature": 0.3}},
            {"id": "topics", "name": "生成选题", "type": "ai", "enabled": True, "config": {"count": 5}},
            {"id": "quality", "name": "检查重复和事实", "type": "guard", "enabled": True, "config": {}},
        ]},
        {"key": "creator", "name": "创作", "kind": "system", "enabled": True, "description": "把选题做成图文、混剪或 AI 视频。", "nodes": [
            {"id": "brief", "name": "读取选题", "type": "context", "enabled": True, "config": {}},
            {"id": "copy", "name": "写文案", "type": "ai", "enabled": True, "config": {"platform": "xhs"}},
            {"id": "media", "name": "生成或选择素材", "type": "media", "enabled": True, "config": {"model": "site_default"}},
            {"id": "quality", "name": "内容检查", "type": "guard", "enabled": True, "config": {}},
        ]},
        {"key": "reviewer", "name": "你来拍板", "kind": "system", "enabled": True, "description": "在发布前检查风险并等你确认。", "nodes": [
            {"id": "check", "name": "检查事实和风险", "type": "guard", "enabled": True, "config": {}},
            {"id": "approval", "name": "等待商家确认", "type": "human", "enabled": True, "config": {}},
        ]},
        {"key": "publisher", "name": "发布", "kind": "system", "enabled": True, "description": "按账号、时段和节奏执行发布。", "nodes": [
            {"id": "account", "name": "检查账号和脉客助手", "type": "guard", "enabled": True, "config": {}},
            {"id": "schedule", "name": "安排发布时间", "type": "rule", "enabled": True, "config": {"per_day": 1}},
            {"id": "publish", "name": "在平台页面发布", "type": "browser", "enabled": True, "config": {}},
            {"id": "evidence", "name": "保存截图和结果", "type": "evidence", "enabled": True, "config": {}},
        ]},
        {"key": "engager", "name": "获客", "kind": "system", "enabled": True, "description": "找出有真实需求的人，起草并确认回复。", "nodes": [
            {"id": "scan", "name": "搜索相关内容", "type": "browser", "enabled": True, "config": {"interval_min": 180}},
            {"id": "filter", "name": "按关键词筛评论", "type": "rule", "enabled": True, "config": {}},
            {"id": "score", "name": "AI 再筛一遍", "type": "ai", "enabled": True, "config": {"min_score": 60}},
            {"id": "draft", "name": "获客号回复评论", "type": "ai", "enabled": True, "config": {}},
            {"id": "approval", "name": "等待商家确认", "type": "human", "enabled": True, "config": {}},
            {"id": "send", "name": "执行回复并留证", "type": "browser", "enabled": True, "config": {}},
            {"id": "nurture", "name": "养号去互动", "type": "browser", "enabled": True, "config": {}},
        ]},
    ]


def _normalize_employees(value: Any) -> list[dict[str, Any]]:
    """收敛员工和节点配置，保留自定义员工但限制字段和数量。"""
    source = value if isinstance(value, list) else []
    defaults = {row["key"]: row for row in default_employees()}
    result: list[dict[str, Any]] = []
    for raw in source[:20]:
        if not isinstance(raw, dict):
            continue
        key = re.sub(r"[^a-zA-Z0-9_-]", "", str(raw.get("key") or ""))[:40]
        if not key or key in {row["key"] for row in result}:
            continue
        base = copy.deepcopy(defaults.get(key, {"key": key, "kind": "custom", "enabled": True, "nodes": []}))
        base.update({"name": str(raw.get("name") or base.get("name") or key)[:40], "kind": "system" if base.get("kind") == "system" else "custom", "enabled": bool(raw.get("enabled", base.get("enabled", True))), "description": str(raw.get("description") or base.get("description") or "")[:200]})
        nodes: list[dict[str, Any]] = []
        for node in (raw.get("nodes") if isinstance(raw.get("nodes"), list) else base.get("nodes", []))[:30]:
            if not isinstance(node, dict):
                continue
            node_id = re.sub(r"[^a-zA-Z0-9_-]", "", str(node.get("id") or ""))[:40]
            if not node_id or any(item["id"] == node_id for item in nodes):
                continue
            nodes.append({"id": node_id, "name": str(node.get("name") or node_id)[:60], "type": str(node.get("type") or "ai")[:20], "enabled": bool(node.get("enabled", True)), "config": node.get("config") if isinstance(node.get("config"), dict) else {}})
        base["nodes"] = nodes
        result.append(base)
    for row in default_employees():
        if row["key"] not in {item["key"] for item in result}:
            result.append(copy.deepcopy(row))
    return result[:20]


def default_definition() -> dict[str, Any]:
    """返回契约第 14.2 节的默认工作流定义。"""
    return {
        "version": 1,
        "stages": [
            {"type": "plan", "topics_per_week": 5, "pillars": ["产品种草", "客户案例", "行业知识"], "ref_keywords": [], "ref_accounts": []},
            {"type": "create", "formats": ["image_text"], "use_assets": "prefer_upload", "images_per_post": 3, "video_seconds": 30, "voice": "", "ai_video_per_week": 0},
            {"type": "review", "mode": "manual"},
            {"type": "publish", "account_ids": [], "slots": ["12:00", "20:00"], "per_day": 1},
            # 契约第 30.2 节：获客号只找人（按词筛评论、可选让 AI 再筛、可选回复），找到的人交给养号去互动
            {
                "type": "engage", "enabled": False, "keywords": [], "benchmarks": [],
                "max_items": 30, "comment_max_age_days": 30,
                "comment_keywords": [], "max_comments": 100, "ai_filter": True, "min_score": 60,
                "scout_reply": False, "actions": ["reply"], "reply_cta": "", "reply_image_id": None,
                "nurture_enabled": False, "nurture_actions": ["like", "comment"],
                "engage_time_range": "", "engage_date_from": "", "engage_date_to": "", "engage_order": "newest",
                "campaign_id": None,
            },
        ],
    }


def stage_map(definition: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {stage.get("type"): stage for stage in definition.get("stages", []) if isinstance(stage, dict)}


def normalize(definition: dict[str, Any] | None) -> dict[str, Any]:
    """把任意工作流输入收敛为五个阶段的合法定义。"""
    base = default_definition()
    incoming = definition if isinstance(definition, dict) else {}
    source = stage_map(incoming)
    for stage in base["stages"]:
        current = source.get(stage["type"], {})
        for key, value in current.items():
            if key in stage:
                stage[key] = copy.deepcopy(value)
    out = stage_map(base)
    out["plan"]["topics_per_week"] = _int_range(out["plan"].get("topics_per_week"), 1, 14, 5)
    pillars = _strings(out["plan"].get("pillars"), 20, 6)
    out["plan"]["pillars"] = pillars or ["产品种草"]
    out["plan"]["ref_keywords"] = _strings(out["plan"].get("ref_keywords"), 30, REF_KEYWORDS_MAX)
    out["plan"]["ref_accounts"] = engage_benchmarks(out["plan"].get("ref_accounts"))[:REF_ACCOUNTS_MAX]
    formats = [item for item in _strings(out["create"].get("formats"), 16, 3) if item in ("image_text", "mix_cut", "ai_video")]
    out["create"]["formats"] = formats or ["image_text"]
    out["create"]["use_assets"] = out["create"].get("use_assets") if out["create"].get("use_assets") in consts.USE_ASSETS else "prefer_upload"
    out["create"]["images_per_post"] = _int_range(out["create"].get("images_per_post"), 1, 9, 3)
    out["create"]["video_seconds"] = _int_range(out["create"].get("video_seconds"), 10, 60, 30)
    out["create"]["voice"] = str(out["create"].get("voice") or "")[:40]
    out["create"]["ai_video_per_week"] = _int_range(out["create"].get("ai_video_per_week"), 0, 7, 0)
    out["review"]["mode"] = out["review"].get("mode") if out["review"].get("mode") in (consts.REVIEW_MANUAL, consts.REVIEW_AUTO) else consts.REVIEW_MANUAL
    out["publish"]["account_ids"] = _int_list(out["publish"].get("account_ids"))
    out["publish"]["slots"] = _slots(out["publish"].get("slots"))
    out["publish"]["per_day"] = _int_range(out["publish"].get("per_day"), 1, 5, 1)
    slots = list(out["publish"]["slots"])
    for slot in consts.DEFAULT_SLOTS:
        if len(slots) >= out["publish"]["per_day"]:
            break
        if slot not in slots:
            slots.append(slot)
    out["publish"]["slots"] = sorted(slots)[:6]
    out["engage"]["enabled"] = bool(out["engage"].get("enabled"))
    out["engage"]["keywords"] = _strings(out["engage"].get("keywords"), 30, 20)
    out["engage"]["benchmarks"] = engage_benchmarks(out["engage"].get("benchmarks"))
    actions = [item for item in _strings(out["engage"].get("actions"), 8, 2) if item in ("reply", "dm")]
    out["engage"]["actions"] = actions or ["reply"]
    out["engage"]["min_score"] = _int_range(out["engage"].get("min_score"), 0, 100, 60)
    out["engage"]["comment_keywords"] = _strings(out["engage"].get("comment_keywords"), 20, 30)
    for key, valid, fallback in (("max_comments", valid_max_comments, 100), ("max_items", valid_max_items, 30), ("comment_max_age_days", valid_comment_age, 30)):
        if not valid(out["engage"].get(key)):
            out["engage"][key] = fallback
    out["engage"]["ai_filter"] = out["engage"].get("ai_filter") is not False
    out["engage"]["scout_reply"] = out["engage"].get("scout_reply") is True
    out["engage"]["reply_cta"] = str(out["engage"].get("reply_cta") or "").strip()[:REPLY_CTA_MAX]
    image_id = out["engage"].get("reply_image_id")
    out["engage"]["reply_image_id"] = image_id if isinstance(image_id, int) and not isinstance(image_id, bool) and image_id > 0 else None
    out["engage"]["nurture_enabled"] = out["engage"].get("nurture_enabled") is True
    nurture_actions = [item for item in _strings(out["engage"].get("nurture_actions"), 8, 3) if item in NURTURE_ACTIONS]
    out["engage"]["nurture_actions"] = nurture_actions or ["like", "comment"]
    from ..mk.time_filter import clean_date_str, valid_time_range
    tr = out["engage"].get("engage_time_range")
    out["engage"]["engage_time_range"] = tr if valid_time_range(tr) else ""
    out["engage"]["engage_date_from"] = clean_date_str(out["engage"].get("engage_date_from")) if out["engage"]["engage_time_range"] == "custom" else ""
    out["engage"]["engage_date_to"] = clean_date_str(out["engage"].get("engage_date_to")) if out["engage"]["engage_time_range"] == "custom" else ""
    from ..mk.engage_order import clean_engage_order
    out["engage"]["engage_order"] = clean_engage_order(out["engage"].get("engage_order"))
    out["engage"]["campaign_id"] = out["engage"].get("campaign_id") if isinstance(out["engage"].get("campaign_id"), int) else None
    return {"version": 1, "stages": [out[item] for item in consts.STAGES], "flows": _normalize_flows(incoming.get("flows"))}


def _normalize_flows(value: Any) -> dict[str, dict[str, list[dict[str, Any]]]]:
    result: dict[str, dict[str, list[dict[str, Any]]]] = {}
    source = value if isinstance(value, dict) else {}
    for role in ROLE_ORDER:
        raw_items = source.get(role, {}).get("custom") if isinstance(source.get(role), dict) else []
        nodes: list[dict[str, Any]] = []
        used: set[str] = set()
        for raw in raw_items if isinstance(raw_items, list) else ():
            if not isinstance(raw, dict):
                continue
            node_id = re.sub(r"[^a-zA-Z0-9_-]", "", str(raw.get("id") or ""))[:40]
            name = str(raw.get("name") or "").strip()[:CUSTOM_NAME_MAX]
            instruction = str(raw.get("instruction") or "").strip()[:CUSTOM_INSTRUCTION_MAX]
            if not node_id or node_id in used or not name or not instruction:
                continue
            used.add(node_id)
            nodes.append({"id": node_id, "name": name, "instruction": instruction, "enabled": bool(raw.get("enabled", True)), "after": str(raw.get("after") or "")})
            if len(nodes) >= MAX_CUSTOM_NODES:
                break
        system_ids = {node["id"] for node in SYSTEM_NODES[role]}
        custom_ids = {node["id"] for node in nodes}
        last_system = SYSTEM_NODES[role][-1]["id"]
        for node in nodes:
            if node["after"] not in system_ids and node["after"] not in custom_ids:
                node["after"] = last_system
        for node in nodes:
            seen: set[str] = set()
            current = node["id"]
            while current in custom_ids:
                if current in seen:
                    node["after"] = last_system
                    break
                seen.add(current)
                current = next(item["after"] for item in nodes if item["id"] == current)
        result[role] = {"custom": nodes}
    return result


def _int_range(value: Any, low: int, high: int, fallback: int) -> int:
    if isinstance(value, bool):
        return fallback
    try:
        value = int(value)
    except (TypeError, ValueError):
        return fallback
    return value if low <= value <= high else fallback


def _strings(value: Any, limit: int, max_items: int) -> list[str]:
    if not isinstance(value, (list, tuple)):
        return []
    return list(dict.fromkeys(str(item).strip()[:limit] for item in value if str(item).strip()))[:max_items]


def _int_list(value: Any) -> list[int]:
    if not isinstance(value, (list, tuple)):
        return []
    result: list[int] = []
    for item in value:
        if isinstance(item, bool):
            continue
        try:
            number = int(item)
        except (TypeError, ValueError):
            continue
        if number > 0 and number not in result:
            result.append(number)
    return result


def _slots(value: Any) -> list[str]:
    if not isinstance(value, (list, tuple)):
        return []
    result = {item for item in value if isinstance(item, str) and re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", item)}
    return sorted(result)[:6]


@dataclass(frozen=True)
class ApplyResult:
    workflow: Workflow
    revision: WorkflowRevision | None
    applied: list[dict[str, Any]]
    rejected: list[dict[str, Any]]


def read_definition(db: Session, workspace_id: int, definition: dict[str, Any] | None) -> dict[str, Any]:
    """读取定义：收敛成合法结构，并丢掉已经不存在或已移除的发布账号（契约第 22.1 节）。

    只影响读出来的结果，不改库里的定义、不产生版本。暂停、登录失效的账号留着：恢复后自动重新生效。
    """
    out = normalize(with_campaign_values(db, workspace_id, definition))
    publish = stage_map(out)["publish"]
    if publish["account_ids"]:
        alive = set(db.scalars(select(PlatformAccount.id).where(PlatformAccount.workspace_id == workspace_id, PlatformAccount.id.in_(publish["account_ids"]), PlatformAccount.removed_at.is_(None))).all())
        publish["account_ids"] = [account_id for account_id in publish["account_ids"] if account_id in alive]
    return out


def workflow_out(db: Session, workflow: Workflow) -> dict[str, Any]:
    return {
        "id": workflow.id,
        "status": workflow.status,
        "revision": workflow.revision,
        "definition": read_definition(db, workflow.workspace_id, workflow.definition),
        "updated_at": iso(workflow.updated_at),
    }


def revision_out(row: WorkflowRevision) -> dict[str, Any]:
    return {"revision": row.revision, "summary": row.summary, "source": row.source, "ops": row.ops or [], "created_at": iso(row.created_at)}


def _profile_values(db: Session, workspace_id: int) -> dict[str, Any]:
    row = db.scalar(select(BrandProfile).where(BrandProfile.workspace_id == workspace_id))
    if row is None:
        return {key: [] if key == "platforms" else "" for key in PROFILE_KEYS} | {"card": None}
    return profile_snapshot(row)


def _set_profile(db: Session, workspace_id: int, key: str, value: Any) -> None:
    row = db.scalar(select(BrandProfile).where(BrandProfile.workspace_id == workspace_id))
    if row is None:
        row = BrandProfile(workspace_id=workspace_id)
        db.add(row)
        db.flush()
    if key == "platforms":
        value = [str(item) for item in value if isinstance(item, str)] if isinstance(value, list) else []
    else:
        value = str(value or "")[:{"brand_name": 60, "industry": 40, "offering": 2000, "audience": 2000, "selling_points": 2000, "tone": 40, "goal": 200, "region": 40}[key]]
    setattr(row, key, value)


def _path_value(definition: dict[str, Any], path: str) -> tuple[dict[str, Any] | None, str]:
    parts = path.split(".", 1)
    if len(parts) != 2:
        return None, ""
    stage = stage_map(definition).get(parts[0])
    return stage, parts[1]


def _valid_account_ids(db: Session, workspace_id: int, values: Any) -> bool:
    ids = _int_list(values)
    return len(ids) == len(values or []) and db.scalar(select(func.count()).select_from(PlatformAccount).where(PlatformAccount.workspace_id == workspace_id, PlatformAccount.id.in_(ids), PlatformAccount.removed_at.is_(None))) == len(ids)


def _flow_nodes(definition: dict[str, Any], role: str) -> list[dict[str, Any]]:
    return definition.get("flows", {}).get(role, {}).get("custom", [])


def _valid_custom_after(definition: dict[str, Any], role: str, node_id: str, after: Any) -> bool:
    if not isinstance(after, str):
        return False
    ids = {node["id"] for node in SYSTEM_NODES[role]} | {node["id"] for node in _flow_nodes(definition, role)}
    if after not in ids or after == node_id:
        return False
    parents = {node["id"]: node.get("after", "") for node in _flow_nodes(definition, role)}
    parents[node_id] = after
    current, seen = node_id, set()
    while current in parents:
        if current in seen:
            return False
        seen.add(current)
        current = parents[current]
    return True


def _valid_custom_text(db: Session, text: Any, limit: int) -> bool:
    # 补充要求是给 AI 看的规则，常写「不要提脚本、外挂、封号、网址」，所以不拿违禁词表拦它；
    # 真正发出去的话术在起草后另有文本检查。
    return isinstance(text, str) and 1 <= len(text.strip()) <= limit


def _valid_image(db: Session, workspace_id: int, value: Any) -> bool:
    from ..content.assets import get_asset

    if not isinstance(value, int) or isinstance(value, bool):
        return False
    try:
        return get_asset(db, workspace_id, value).kind == "image"
    except AppError:
        return False


def _custom_id(nodes: list[dict[str, Any]]) -> str:
    ids = {node["id"] for node in nodes}
    while True:
        value = "c_" + secrets.token_hex(2)
        if value not in ids:
            return value


def _validate_op(db: Session, workspace_id: int, definition: dict[str, Any], raw: Any) -> tuple[dict[str, Any] | None, str | None]:
    if not isinstance(raw, dict):
        return None, "指令格式不正确"
    op = raw.get("op")
    path = raw.get("path")
    if op not in ("set", "add", "remove") or not isinstance(path, str):
        return None, "指令格式不正确"
    parts = path.split(".")
    if parts[:1] == ["flow"]:
        if len(parts) == 3 and parts[2] == "custom":
            role = parts[1]
            if role not in ROLE_ORDER:
                return None, "这个岗位不存在"
            nodes = _flow_nodes(definition, role)
            value = raw.get("value")
            if op == "add":
                if len(nodes) >= MAX_CUSTOM_NODES:
                    return None, "这个岗位最多加 8 个节点"
                if not isinstance(value, dict) or not _valid_custom_text(db, value.get("name"), CUSTOM_NAME_MAX) or not _valid_custom_text(db, value.get("instruction"), CUSTOM_INSTRUCTION_MAX):
                    return None, f"节点名称要 1 到 {CUSTOM_NAME_MAX} 个字，补充要求要 1 到 {CUSTOM_INSTRUCTION_MAX} 个字"
                if not _valid_custom_after(definition, role, "", value.get("after")):
                    return None, "after 必须指向这个岗位已有的节点"
                value = {"id": _custom_id(nodes), "name": value["name"].strip(), "instruction": value["instruction"].strip(), "enabled": True, "after": value["after"]}
                return {"op": op, "path": path, "value": value}, None
            if op == "remove" and isinstance(value, str) and any(node["id"] == value for node in nodes):
                return {"op": op, "path": path, "value": value}, None
            return None, "只能删除这个岗位的自定义节点"
        if len(parts) == 5 and parts[2] == "node":
            role, node_id, field = parts[1], parts[3], parts[4]
            if role not in ROLE_ORDER:
                return None, "这个岗位不存在"
            node = next((item for item in _flow_nodes(definition, role) if item["id"] == node_id), None)
            if node is None:
                return None, "系统节点不能修改" if any(item["id"] == node_id for item in SYSTEM_NODES[role]) else "这个节点不存在"
            if op != "set" or field not in ("name", "instruction", "enabled", "after"):
                return None, "自定义节点只支持 set 修改"
            value = raw.get("value")
            if field == "name" and not _valid_custom_text(db, value, CUSTOM_NAME_MAX):
                return None, f"节点名称要 1 到 {CUSTOM_NAME_MAX} 个字"
            if field == "instruction" and not _valid_custom_text(db, value, CUSTOM_INSTRUCTION_MAX):
                return None, f"补充要求要 1 到 {CUSTOM_INSTRUCTION_MAX} 个字"
            if field == "enabled" and not isinstance(value, bool):
                return None, "节点开关必须是布尔值"
            if field == "after" and not _valid_custom_after(definition, role, node_id, value):
                return None, "after 不合法或会形成循环"
            return {"op": op, "path": path, "value": value.strip() if isinstance(value, str) and field in ("name", "instruction") else value}, None
    if path.startswith("profile."):
        key = path[8:]
        if op != "set" or key not in PROFILE_KEYS:
            return None, "这个定位字段不支持这样的修改"
        value = raw.get("value")
        if key == "platforms":
            if not isinstance(value, list) or not value or not all(isinstance(item, str) for item in value):
                return None, "平台至少选择一个"
        elif not isinstance(value, str):
            return None, "定位字段必须是文字"
        return {"op": op, "path": path, "value": value}, None
    stage, key = _path_value(definition, path)
    if stage is None or key not in stage:
        return None, "这个配置项暂不支持修改"
    value = raw.get("value")
    if op in ("add", "remove") and not isinstance(stage[key], list):
        return None, "只有列表配置支持新增或删除"
    if op == "set":
        valid = True
        if path == "plan.topics_per_week":
            valid = isinstance(value, int) and not isinstance(value, bool) and 1 <= value <= 14
        elif path == "plan.pillars":
            valid = isinstance(value, list) and 1 <= len(value) <= 6 and all(isinstance(item, str) and 0 < len(item) <= 20 for item in value)
        elif path == "plan.ref_keywords":
            valid = isinstance(value, list) and len(value) <= REF_KEYWORDS_MAX and all(isinstance(item, str) and 0 < len(item.strip()) <= 30 for item in value)
        elif path == "plan.ref_accounts":
            valid = isinstance(value, list) and len(value) <= REF_ACCOUNTS_MAX and len(engage_benchmarks(value)) == len(value)
            if valid:
                value = engage_benchmarks(value)
        elif path == "create.formats":
            valid = isinstance(value, list) and bool(value) and set(value) <= {"image_text", "mix_cut", "ai_video"}
        elif path == "create.use_assets":
            valid = value in consts.USE_ASSETS
        elif path == "create.images_per_post":
            valid = isinstance(value, int) and 1 <= value <= 9
        elif path == "create.video_seconds":
            valid = isinstance(value, int) and 10 <= value <= 60
        elif path == "create.voice":
            valid = isinstance(value, str) and len(value) <= 40
        elif path == "create.ai_video_per_week":
            valid = isinstance(value, int) and 0 <= value <= 7
        elif path == "review.mode":
            valid = value in ("manual", "auto")
        elif path == "publish.account_ids":
            valid = isinstance(value, list) and _valid_account_ids(db, workspace_id, value)
        elif path == "publish.slots":
            valid = isinstance(value, list) and 1 <= len(set(value)) <= 6 and all(isinstance(item, str) and re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", item) for item in value)
        elif path == "publish.per_day":
            valid = isinstance(value, int) and 1 <= value <= 5
        elif path == "engage.enabled":
            valid = isinstance(value, bool)
        elif path == "engage.keywords":
            valid = isinstance(value, list) and len(value) <= 20 and all(isinstance(item, str) and 0 < len(item) <= 30 for item in value)
        elif path == "engage.benchmarks":
            valid = isinstance(value, list) and len(value) <= 20 and len(engage_benchmarks(value)) == len(value)
            if valid:
                value = engage_benchmarks(value)
        elif path == "engage.actions":
            valid = isinstance(value, list) and bool(value) and set(value) <= {"reply", "dm"}
        elif path == "engage.min_score":
            valid = isinstance(value, int) and 0 <= value <= 100
        elif path == "engage.comment_keywords":
            valid = isinstance(value, list) and len(value) <= 30 and all(isinstance(item, str) and 0 < len(item.strip()) <= 20 for item in value)
        elif path == "engage.max_comments":
            valid = valid_max_comments(value)
        elif path == "engage.max_items":
            valid = valid_max_items(value)
        elif path == "engage.comment_max_age_days":
            valid = valid_comment_age(value)
        elif path in ("engage.ai_filter", "engage.scout_reply", "engage.nurture_enabled"):
            valid = isinstance(value, bool)
        elif path == "engage.nurture_actions":
            valid = isinstance(value, list) and bool(value) and all(isinstance(item, str) for item in value) and set(value) <= set(NURTURE_ACTIONS)
        elif path == "engage.reply_cta":
            valid = isinstance(value, str) and len(value.strip()) <= REPLY_CTA_MAX
            if valid:
                value = value.strip()
        elif path == "engage.reply_image_id":
            if value is not None and not _valid_image(db, workspace_id, value):
                return None, "默认附图要从素材库里选一张图片"
            valid = True
        elif path == "engage.engage_time_range":
            from ..mk.time_filter import valid_time_range
            valid = valid_time_range(value)
        elif path in ("engage.engage_date_from", "engage.engage_date_to"):
            from ..mk.time_filter import valid_date_str
            valid = valid_date_str(value)
            if valid:
                value = str(value or "").strip()
        elif path == "engage.engage_order":
            from ..mk.engage_order import valid_engage_order
            valid = valid_engage_order(value)
        if not valid:
            return None, "这个配置值不合法"
    elif op in ("add", "remove"):
        if path in ("plan.pillars", "plan.ref_keywords", "create.formats", "publish.account_ids", "publish.slots", "engage.keywords", "engage.actions", "engage.comment_keywords", "engage.nurture_actions"):
            if path == "publish.account_ids":
                valid = isinstance(value, int) and _valid_account_ids(db, workspace_id, [value])
            elif path == "publish.slots":
                valid = isinstance(value, str) and re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", value) is not None
            elif path in ("engage.keywords", "plan.ref_keywords"):
                valid = isinstance(value, str) and 0 < len(value) <= 30
            elif path == "engage.actions":
                valid = value in ("reply", "dm")
            elif path == "engage.comment_keywords":
                valid = isinstance(value, str) and 0 < len(value.strip()) <= 20
            elif path == "engage.nurture_actions":
                valid = value in NURTURE_ACTIONS
            elif path == "create.formats":
                valid = value in ("image_text", "mix_cut", "ai_video")
            else:
                valid = isinstance(value, str) and 0 < len(value) <= 20
            if not valid:
                return None, "这个配置值不合法"
        else:
            return None, "这个配置项不支持新增或删除"
    return {"op": op, "path": path, "value": value}, None


NURTURE_ACTIONS = ("like", "comment", "follow")
_NURTURE_NAMES = {"like": "点赞", "comment": "评论", "follow": "关注"}
_FORMAT_NAMES = {"image_text": "图文", "mix_cut": "混剪视频", "ai_video": "AI 视频"}
_USE_ASSETS_NAMES = {"prefer_upload": "优先用上传素材", "ai_only": "全部由 AI 生成", "upload_only": "只用上传素材"}
_ENGAGE_ACTION_NAMES = {"reply": "回复评论", "dm": "发私信"}
_PLATFORM_NAMES = {"xhs": "小红书", "douyin": "抖音", "fake": "演示平台"}
_SWITCH_SUMMARY = {
    "engage.enabled": ("打开了自动找客户", "暂停了自动找客户"),
    "engage.ai_filter": ("打开了 AI 再筛一遍", "关掉了 AI 筛选，带关键词的评论直接算潜在客户"),
    "engage.scout_reply": ("获客号会回复评论", "获客号只找人，不回复评论"),
    "engage.nurture_enabled": ("打开了养号互动", "关掉了养号互动"),
}
_FIELD_LABELS = {
    "plan.topics_per_week": "每周选题",
    "plan.pillars": "内容方向",
    "plan.ref_keywords": "参考笔记搜索词",
    "plan.ref_accounts": "参考账号",
    "create.formats": "内容形式",
    "create.use_assets": "画面来源",
    "create.images_per_post": "每条图文配图",
    "create.video_seconds": "视频时长",
    "create.voice": "配音",
    "create.ai_video_per_week": "每周 AI 视频",
    "review.mode": "审核方式",
    "publish.account_ids": "发布账号",
    "publish.slots": "发布时段",
    "publish.per_day": "每天发布",
    "engage.keywords": "获客关键词",
    "engage.benchmarks": "对标账号",
    "engage.actions": "获客动作",
    "engage.min_score": "意向分门槛",
    "engage.comment_keywords": "评论筛选词",
    "engage.max_comments": "每条内容读评论数",
    "engage.max_items": "每轮看内容数",
    "engage.comment_max_age_days": "只读最近几天的评论",
    "engage.nurture_actions": "养号互动动作",
    "profile.brand_name": "品牌名",
    "profile.industry": "行业",
    "profile.offering": "主营产品",
    "profile.audience": "目标客群",
    "profile.selling_points": "核心卖点",
    "profile.tone": "说话语气",
    "profile.goal": "运营目标",
    "profile.platforms": "运营平台",
    "profile.region": "所在地区",
}
_FIELD_UNITS = {
    "plan.topics_per_week": " 个",
    "create.images_per_post": " 张",
    "create.video_seconds": " 秒",
    "create.ai_video_per_week": " 条",
    "publish.per_day": " 条",
    "engage.min_score": " 分",
    "engage.max_items": " 条",
    "engage.max_comments": " 条",
}


def _human_value(path: str, value: Any) -> str:
    if path == "create.formats":
        return "、".join(_FORMAT_NAMES.get(item, str(item)) for item in value) if isinstance(value, list) else _FORMAT_NAMES.get(str(value), str(value))
    if path == "create.use_assets":
        return _USE_ASSETS_NAMES.get(str(value), str(value))
    if path == "review.mode":
        return "自动发布" if value == "auto" else "先确认"
    if path == "engage.actions":
        return "、".join(_ENGAGE_ACTION_NAMES.get(item, str(item)) for item in value) if isinstance(value, list) else _ENGAGE_ACTION_NAMES.get(str(value), str(value))
    if path == "engage.nurture_actions":
        return "、".join(_NURTURE_NAMES.get(item, str(item)) for item in value) if isinstance(value, list) else _NURTURE_NAMES.get(str(value), str(value))
    if path == "profile.platforms":
        return "、".join(_PLATFORM_NAMES.get(item, str(item)) for item in value) if isinstance(value, list) else _PLATFORM_NAMES.get(str(value), str(value))
    if isinstance(value, list):
        return "、".join(str(item) for item in value)
    return str(value)


def _human_summary(op: dict[str, Any]) -> str:
    path, value = op["path"], op.get("value")
    if op["op"] == "set" and path in _SWITCH_SUMMARY:
        return _SWITCH_SUMMARY[path][0 if value else 1]
    if op["op"] == "set" and path == "create.voice":
        return f"配音改为 {value}" if value else "配音改为默认"
    if op["op"] == "set" and path == "publish.account_ids":
        return f"指定了 {len(value)} 个发布账号" if isinstance(value, list) and value else "发布账号改为全部可用账号"
    if op["op"] == "set" and path == "engage.max_comments" and value == 0:
        return "每条内容的评论改为读完全部"
    if op["op"] == "set" and path == "engage.comment_max_age_days":
        return "评论不限发布时间，全部都读" if value == 0 else f"只读最近 {value} 天的评论"
    if path == "engage.comment_keywords" and isinstance(value, list) and not value:
        return "清空了评论筛选词，读到的评论都往下走"
    if path == "engage.keywords" and isinstance(value, list) and not value:
        return "清空了获客关键词"
    if path == "engage.reply_cta":
        return f"回复结尾引导话改为：{value}" if value else "清空了回复结尾引导话，改用默认的"
    if path == "engage.reply_image_id":
        return "设置了回复默认附图" if value else "去掉了回复默认附图"
    if path == "engage.engage_time_range":
        names = {"": "不限时间", "today": "今天", "week": "本周", "month": "本月", "year": "本年", "custom": "自定义时间段"}
        return f"互动时间范围改为：{names.get(str(value or ''), value)}"
    if path == "engage.engage_date_from":
        return f"互动开始日期改为：{value}" if value else "清空了互动开始日期"
    if path == "engage.engage_date_to":
        return f"互动结束日期改为：{value}" if value else "清空了互动结束日期"
    if path == "engage.engage_order":
        from ..mk.engage_order import ENGAGE_ORDER_NAMES
        return f"回复顺序改为：{ENGAGE_ORDER_NAMES.get(str(value or ''), value)}"
    if path == "engage.benchmarks":
        names = [item.get("name") or item.get("url") for item in value or []]
        return f"对标账号改为：{'、'.join(names)}" if names else "清空了对标账号"
    if path == "plan.ref_accounts":
        names = [item.get("name") or item.get("url") for item in value or []]
        return f"参考账号改为：{'、'.join(names)}" if names else "清空了参考账号"
    if path == "plan.ref_keywords" and isinstance(value, list):
        return f"参考笔记搜索词改为：{'、'.join(value)}" if value else "清空了参考笔记搜索词"
    if path.startswith("flow."):
        parts = path.split(".")
        role = parts[1] if len(parts) > 1 else ""
        role_names = {key: name for key, name, _stage in consts.ROLES}
        role_label = role_names.get(role, role)
        if path.endswith(".custom"):
            name = value.get("name") if isinstance(value, dict) else value
            return f"给{role_label}岗位加了一步：{name}" if op["op"] == "add" else f"从{role_label}岗位移除了一步：{name}"
        if len(parts) == 5 and parts[2] == "node":
            field = parts[4]
            if field == "enabled":
                return f"启用了{role_label}岗位的自定义步骤" if value else f"停用了{role_label}岗位的自定义步骤"
            if field == "name":
                return f"{role_label}岗位步骤名称改为：{value}"
            if field == "instruction":
                return f"修改了{role_label}岗位的步骤要求"
            if field == "after":
                return f"调整了{role_label}岗位的步骤顺序"
    label = _FIELD_LABELS.get(path, path)
    text = _human_value(path, value)
    if op["op"] == "add":
        return f"新增{label}：{text}"
    if op["op"] == "remove":
        return f"移除{label}：{text}"
    unit = _FIELD_UNITS.get(path, "")
    if unit:
        return f"{label}改为 {text}{unit}"
    return f"{label}改为 {text}"


def _apply_one(definition: dict[str, Any], profile: dict[str, Any], op: dict[str, Any]) -> None:
    if op["path"].startswith("profile."):
        profile[op["path"][8:]] = op["value"]
        return
    if op["path"].startswith("flow."):
        parts = op["path"].split(".")
        nodes = _flow_nodes(definition, parts[1])
        if parts[2] == "custom":
            if op["op"] == "add":
                nodes.append(copy.deepcopy(op["value"]))
            else:
                definition["flows"][parts[1]]["custom"] = [node for node in nodes if node["id"] != op["value"]]
            return
        node = next(node for node in nodes if node["id"] == parts[3])
        node[parts[4]] = copy.deepcopy(op["value"])
        return
    stage, key = _path_value(definition, op["path"])
    assert stage is not None
    if op["op"] == "set":
        stage[key] = copy.deepcopy(op["value"])
    elif op["op"] == "add" and op["value"] not in stage[key]:
        stage[key].append(op["value"])
    elif op["op"] == "remove" and op["value"] in stage[key]:
        if len(stage[key]) > 1 or op["path"] not in ("create.formats", "engage.actions", "engage.nurture_actions"):
            stage[key].remove(op["value"])


def _snapshot(db: Session, workspace_id: int, workflow: Workflow) -> dict[str, Any]:
    return {"definition": normalize(with_campaign_values(db, workspace_id, workflow.definition)), "profile": _profile_values(db, workspace_id)}


def apply_ops(db: Session, workspace: Any, ops: list[dict[str, Any]], *, source: str, user_id: int | None = None, message_id: int | None = None) -> ApplyResult:
    """逐条校验并应用白名单工作流指令。"""
    workflow = db.scalar(select(Workflow).where(Workflow.workspace_id == workspace.id))
    if workflow is None:
        raise NotFound("工作流还没有搭建", code="workflow_missing")
    current = normalize(with_campaign_values(db, workspace.id, workflow.definition))
    profile = _profile_values(db, workspace.id)
    applied: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []
    for raw in ops or []:
        op, reason = _validate_op(db, workspace.id, current, raw)
        if reason:
            rejected.append({"op": raw, "reason": reason})
            continue
        assert op is not None
        _apply_one(current, profile, op)
        current = normalize(current)
        applied.append(op)
    if not applied:
        return ApplyResult(workflow, None, [], rejected)
    workflow.definition = normalize(current)
    workflow.revision += 1
    db.flush()
    revision = WorkflowRevision(
        workflow_id=workflow.id,
        revision=workflow.revision,
        snapshot={"definition": workflow.definition, "profile": profile},
        ops=applied,
        summary="；".join(_human_summary(item) for item in applied)[:200],
        source=source,
        message_id=message_id,
        created_by=user_id,
    )
    db.add(revision)
    db.flush()
    for key in PROFILE_KEYS:
        if key in profile:
            _set_profile(db, workspace.id, key, profile[key])
    from .engage import sync

    sync(db, workspace, workflow)
    db.flush()
    return ApplyResult(workflow, revision, applied, rejected)


def create_workflow(db: Session, workspace: Any, definition: dict[str, Any], *, source: str = "system", summary: str = "搭建团队") -> Workflow:
    """创建工作流和第一条系统版本，重复调用返回已有工作流。"""
    existing = db.scalar(select(Workflow).where(Workflow.workspace_id == workspace.id))
    if existing is not None:
        return existing
    workflow = Workflow(workspace_id=workspace.id, status=consts.WORKFLOW_ACTIVE, revision=1, definition=normalize(definition), gift_state=consts.GIFT_NONE)
    db.add(workflow)
    db.flush()
    db.add(WorkflowRevision(workflow_id=workflow.id, revision=1, snapshot={"definition": workflow.definition, "profile": _profile_values(db, workspace.id)}, ops=[], summary=summary[:200], source=source))
    db.flush()
    return workflow


def undo(db: Session, workspace: Any) -> tuple[Workflow, WorkflowRevision]:
    """恢复最近一个尚未撤销的非 undo 版本。"""
    workflow = db.scalar(select(Workflow).where(Workflow.workspace_id == workspace.id))
    if workflow is None:
        raise NotFound("工作流还没有搭建", code="workflow_missing")
    revisions = db.scalars(select(WorkflowRevision).where(WorkflowRevision.workflow_id == workflow.id).order_by(WorkflowRevision.revision)).all()
    by_revision = {row.revision: row for row in revisions}
    # 已经被撤销过的修改。`undone` 记的是被撤销的那个版本；更早写入的记录只有 `undo_target`（恢复到的版本），被撤销的是它的下一个
    undone: set[int] = set()
    for row in revisions:
        if row.source != consts.SOURCE_UNDO:
            continue
        snapshot = row.snapshot or {}
        if snapshot.get("undone"):
            undone.add(int(snapshot["undone"]))
        elif snapshot.get("undo_target"):
            undone.add(int(snapshot["undo_target"]) + 1)
    # 撤销最近一次还没撤销过的修改：回到它前一个版本的快照。第 1 版是搭建时的初始定义，不能撤销
    target = next((row for row in reversed(revisions) if row.source != consts.SOURCE_UNDO and row.revision > 1 and row.revision not in undone), None)
    before = by_revision.get(target.revision - 1) if target is not None else None
    if target is None or before is None:
        raise AppError("没有可以撤销的修改", code="nothing_to_undo")
    previous = before.snapshot or {}
    workflow.definition = normalize(with_campaign_values(db, workspace.id, previous.get("definition")))
    profile = previous.get("profile") or {}
    workflow.revision += 1
    db.flush()
    for key in PROFILE_KEYS:
        if key in profile:
            _set_profile(db, workspace.id, key, profile[key])
    revision = WorkflowRevision(workflow_id=workflow.id, revision=workflow.revision, snapshot={"definition": workflow.definition, "profile": profile, "undone": target.revision, "undo_target": before.revision}, ops=[], summary=f"撤销：{target.summary}"[:200], source=consts.SOURCE_UNDO)
    db.add(revision)
    db.flush()
    from .engage import sync

    sync(db, workspace, workflow)
    return workflow, revision
