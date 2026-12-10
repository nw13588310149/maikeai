"""选题的增删改查、生成和七天铺排。"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..ai import plan_topics
from ..core.db import utcnow
from ..core.errors import AppError, NotFound
from ..core.util import CN_TZ
from ..mk.aiquota import charge, ensure, llm_config
from ..mk.models import PlatformAccount
from . import consts
from .models import BrandProfile, Topic, Workflow
from .profile import brief_from_profile
from .workflow import normalize, stage_map
from ..content.prefs import get_prefs


def today_beijing(now: datetime | None = None) -> date:
    """北京时间的今天。传入不带时区的时间按 UTC 处理（库里的时间都是这样）。"""
    current = now or datetime.now(CN_TZ)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    return current.astimezone(CN_TZ).date()


def topic_out(topic: Topic) -> dict[str, Any]:
    return {
        "id": topic.id,
        "pillar": topic.pillar,
        "title": topic.title,
        "angle": topic.angle,
        "format": topic.format,
        "planned_date": topic.planned_date,
        "status": topic.status,
        "content_id": topic.content_id,
        "origin": topic.origin,
    }


def _profile(db: Session, workspace_id: int) -> BrandProfile:
    row = db.scalar(select(BrandProfile).where(BrandProfile.workspace_id == workspace_id))
    if row is None:
        raise AppError("请先完成品牌定位", code="profile_missing", status=409)
    return row


def _assets_allow_mix_cut(db: Session, workspace_id: int) -> bool:
    from ..content.models import Asset

    return db.scalar(select(func.count()).select_from(Asset).where(Asset.workspace_id == workspace_id, Asset.source == "upload", Asset.status == "ready", Asset.deleted_at.is_(None), Asset.kind.in_(["image", "video"]))) > 0


def _formats(db: Session, workspace_id: int, create: dict[str, Any], n: int) -> list[str]:
    values = [item for item in create.get("formats", ["image_text"]) if item in ("image_text", "mix_cut", "ai_video")]
    if "mix_cut" in values and not _assets_allow_mix_cut(db, workspace_id):
        values = [item for item in values if item != "mix_cut"]
    values = values or ["image_text"]
    ai_cap = int(create.get("ai_video_per_week", 0) or 0)
    result: list[str] = []
    ai_count = 0
    for index in range(n):
        choice = values[index % len(values)]
        if choice == "ai_video" and ai_count >= ai_cap:
            choice = "image_text"
        if choice == "ai_video":
            ai_count += 1
        result.append(choice)
    return result


def _dates(db: Session, workspace_id: int, n: int, start: date) -> list[str]:
    used = {row for row in db.scalars(select(Topic.planned_date).where(Topic.workspace_id == workspace_id, Topic.planned_date >= start.isoformat(), Topic.planned_date <= (start + timedelta(days=6)).isoformat(), Topic.status == consts.TOPIC_PLANNED)).all()}
    if n <= 0:
        return []
    positions = [round(index * 6 / max(1, n - 1)) for index in range(n)]
    result: list[str] = []
    for position in positions:
        position = max(0, min(6, position))
        while position < 7 and (start + timedelta(days=position)).isoformat() in used:
            position += 1
        if position >= 7:
            position = 6
            while position >= 0 and (start + timedelta(days=position)).isoformat() in used:
                position -= 1
        if position < 0:
            position = 6
        value = (start + timedelta(days=position)).isoformat()
        used.add(value)
        result.append(value)
    return result


def _winners(db: Session, workspace_id: int, today: Any) -> list[dict[str, Any]]:
    """最近 30 天里我们自己发的、带来客人最多的内容，给策划当参考（战报里的 top_content，只留自己的）。"""
    from ..content.report import top_content

    rows = top_content(db, workspace_id, today.isoformat(), days=30, limit=5)
    return [{"title": row["title"], "leads": row["leads"], "won": row["won"]} for row in rows if row["ours"]]


def generate_and_store(db: Session, workspace: Any, *, n: int | None = None, charge_units: bool = True, now: datetime | None = None) -> list[Topic]:
    """只补齐七天内缺少的选题，并按日期和形式铺排。"""
    workflow = db.scalar(select(Workflow).where(Workflow.workspace_id == workspace.id))
    if workflow is None:
        raise NotFound("工作流还没有搭建", code="workflow_missing")
    definition = normalize(workflow.definition)
    stages = stage_map(definition)
    target = int(n if n is not None else stages["plan"]["topics_per_week"])
    start = today_beijing(now)
    end = start + timedelta(days=6)
    existing = db.scalars(select(Topic).where(Topic.workspace_id == workspace.id, Topic.planned_date >= start.isoformat(), Topic.planned_date <= end.isoformat(), Topic.status == consts.TOPIC_PLANNED)).all()
    missing = max(0, target - len(existing))
    if missing == 0:
        return list(existing)
    profile = _profile(db, workspace.id)
    if charge_units:
        ensure(db, workspace.id, consts.AI_UNITS_TOPICS)
    from .references import collect, used_marker

    avoid = [row.title for row in db.scalars(select(Topic).where(Topic.workspace_id == workspace.id).order_by(Topic.id.desc()).limit(30)).all()]
    references = collect(db, workspace.id, now)
    result, usage = plan_topics(
        llm_config(db),
        brief_from_profile({key: getattr(profile, key) for key in ("brand_name", "industry", "offering", "audience", "selling_points", "tone", "goal", "platforms", "region")} ),
        profile.card or {},
        pillars=stages["plan"]["pillars"],
        formats=stages["create"]["formats"],
        n=missing,
        avoid_titles=avoid,
        workflow_instruction="\n".join(get_prefs(db, workspace.id).planner_instructions),
        references=references,
        winners=_winners(db, workspace.id, start),
    )
    if charge_units:
        charge(db, workspace.id, consts.AI_UNITS_TOPICS, usage)
    dates = _dates(db, workspace.id, len(result), start)
    formats = _formats(db, workspace.id, stages["create"], len(result))
    rows: list[Topic] = []
    for index, item in enumerate(result):
        angle = str(item.get("angle") or "")
        if item.get("ref") is not None:
            marker = used_marker(references[item["ref"]])
            angle = f"{angle[:299 - len(marker)]} {marker}"
        row = Topic(
            workspace_id=workspace.id,
            workflow_id=workflow.id,
            pillar=str(item.get("pillar") or stages["plan"]["pillars"][index % len(stages["plan"]["pillars"])])[:40],
            title=str(item.get("title") or "未命名选题")[:120],
            angle=angle[:300],
            format=formats[index],
            planned_date=dates[index],
            status=consts.TOPIC_PLANNED,
            origin=consts.TOPIC_ORIGIN_AI,
        )
        db.add(row)
        rows.append(row)
    db.flush()
    return existing + rows


def create_topic(db: Session, workspace: Any, data: dict[str, Any]) -> Topic:
    """创建一条用户选题。"""
    workflow = db.scalar(select(Workflow).where(Workflow.workspace_id == workspace.id))
    if workflow is None:
        raise NotFound("工作流还没有搭建", code="workflow_missing")
    planned = str(data.get("planned_date") or "")
    try:
        date.fromisoformat(planned)
    except ValueError as exc:
        raise AppError("日期格式不正确") from exc
    row = Topic(workspace_id=workspace.id, workflow_id=workflow.id, pillar=str(data.get("pillar") or "")[:40], title=str(data.get("title") or "")[:120], angle=str(data.get("angle") or "")[:300], format=str(data.get("format") or "image_text"), planned_date=planned, status=consts.TOPIC_PLANNED, origin=consts.TOPIC_ORIGIN_USER)
    if not row.title:
        raise AppError("请填写选题标题")
    if row.format not in ("image_text", "mix_cut", "ai_video"):
        raise AppError("内容形式不支持")
    db.add(row)
    db.commit()
    return row


def mark_gift(db: Session, workspace_id: int, n: int = consts.GIFT_POSTS) -> list[Topic]:
    """见面礼用哪几个选题：已经标过的照用；不够时从还没用掉的选题里按日期补，标成 `gift`。

    见面礼是「3 条成品图文」，所以补进来的选题形式一律改成图文。只 flush，不提交。
    """
    chosen = list(db.scalars(select(Topic).where(Topic.workspace_id == workspace_id, Topic.origin == consts.TOPIC_ORIGIN_GIFT).order_by(Topic.planned_date, Topic.id).limit(n)).all())
    missing = n - len(chosen)
    if missing > 0:
        rows = db.scalars(
            select(Topic)
            .where(Topic.workspace_id == workspace_id, Topic.origin != consts.TOPIC_ORIGIN_GIFT, Topic.status == consts.TOPIC_PLANNED, Topic.content_id.is_(None))
            .order_by(Topic.planned_date, Topic.id)
            .limit(missing)
        ).all()
        for row in rows:
            row.origin = consts.TOPIC_ORIGIN_GIFT
            row.format = "image_text"
        chosen.extend(rows)
        db.flush()
    return chosen


def update_topic(db: Session, workspace: Any, topic_id: int, data: dict[str, Any]) -> Topic:
    row = db.get(Topic, topic_id)
    if row is None or row.workspace_id != workspace.id:
        raise NotFound("选题不存在")
    if row.status == consts.TOPIC_USED:
        raise AppError("已经使用的选题不能修改", code="topic_used", status=409)
    values = {key: str(data[key]).strip() for key in ("title", "pillar", "angle", "format", "planned_date") if data.get(key) is not None}
    if "title" in values and not values["title"]:
        raise AppError("请填写选题标题")
    if "format" in values and values["format"] not in ("image_text", "mix_cut", "ai_video"):
        raise AppError("内容形式不支持")
    if "planned_date" in values:
        try:
            date.fromisoformat(values["planned_date"])
        except ValueError as exc:
            raise AppError("日期格式不正确") from exc
    for key, value in values.items():
        setattr(row, key, value[:{"title": 120, "pillar": 40, "angle": 300}.get(key, 16)])
    db.commit()
    return row


def delete_topic(db: Session, workspace: Any, topic_id: int) -> None:
    row = db.get(Topic, topic_id)
    if row is None or row.workspace_id != workspace.id:
        raise NotFound("选题不存在")
    if row.status == consts.TOPIC_USED:
        raise AppError("已经使用的选题不能删除", code="topic_used", status=409)
    row.status = consts.TOPIC_SKIPPED
    db.commit()
