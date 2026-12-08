"""对话与工作流的调度任务（契约第 19 节）。`api/worker.py` 把 `JOBS` 合并进自己的任务表。

每个工作区各自放在保存点里处理：某一个出错（额度用完、模型不可用）只回滚它自己，不挡住别的工作区。
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterator
from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import notify
from ..ai import AiError
from ..content import consts as content_consts
from ..content.models import ContentItem
from ..content.report import day_report
from ..content.service import create_item
from ..core.db import utcnow
from ..core.errors import AppError
from ..core.util import CN_TZ
from ..models import Workspace
from ..workspaces.service import is_active, subscription_of
from . import consts
from .models import Topic, Workflow
from .sessions import cleanup_guests
from .topics import generate_and_store, today_beijing
from .workflow import normalize, stage_map

log = logging.getLogger("flow.jobs")

PRODUCE_PER_RUN = 2                         # flow_produce 每个工作流每次最多开做几条
REPORT_HOUR = 21                            # 北京时间几点之后发当天的战报


def _running(db: Session) -> Iterator[tuple[Workflow, Workspace]]:
    """订阅有效、没有暂停的工作流。"""
    for workflow in db.scalars(select(Workflow).where(Workflow.status == consts.WORKFLOW_ACTIVE).order_by(Workflow.id)).all():
        workspace = db.get(Workspace, workflow.workspace_id)
        if workspace is not None and is_active(subscription_of(db, workspace.id)):
            yield workflow, workspace


def flow_plan(db: Session, now: datetime | None = None) -> int:
    """今天起 7 天内的选题不够 `topics_per_week` 时补齐（先看额度，10 额度一批）。返回新排的选题数。

    「够不够」把已经做成内容的也算上：只数还没用的话，选题一被用掉就会马上补一个、当天又被做掉，
    一个工作区一天能做出几十条内容，把额度耗光。
    """
    start = today_beijing(now)
    end = start + timedelta(days=consts.PLAN_WINDOW_DAYS - 1)
    count = 0
    for workflow, workspace in _running(db):
        target = int(stage_map(normalize(workflow.definition))[consts.STAGE_PLAN]["topics_per_week"])
        rows = db.execute(
            select(Topic.status, func.count()).where(Topic.workspace_id == workspace.id, Topic.planned_date >= start.isoformat(), Topic.planned_date <= end.isoformat()).group_by(Topic.status)
        ).all()
        by_status = {status: int(value) for status, value in rows}
        planned = by_status.get(consts.TOPIC_PLANNED, 0)
        missing = target - planned - by_status.get(consts.TOPIC_USED, 0)
        if missing <= 0:
            continue
        try:
            with db.begin_nested():
                count += len(generate_and_store(db, workspace, n=planned + missing, now=now)) - planned
        except (AppError, AiError) as exc:
            # 额度用完、还没有定位、模型暂时不可用：这个工作区下次再试
            log.info("flow_plan 跳过工作区 %s：%s", workspace.id, exc)
        db.commit()
    return count


def flow_refs(db: Session, now: datetime | None = None) -> int:
    """每天给填了参考词、参考账号的工作区排一次读参考笔记的任务。返回新排的任务数。"""
    from .references import schedule

    now = now or utcnow()
    count = 0
    for workflow, workspace in _running(db):
        if workspace.automation_paused_at is not None:
            continue
        count += schedule(db, workflow, workspace, now)
        db.commit()
    return count


def flow_produce(db: Session, now: datetime | None = None) -> int:
    """计划日期在明天及以前、还没用掉的选题：建内容并排制作任务，选题记 `used`。

    每个工作流每次最多 2 条；同一个工作区同时在做的内容不超过 3 条。
    """
    deadline = (today_beijing(now) + timedelta(days=1)).isoformat()
    count = 0
    for _workflow, workspace in _running(db):
        producing = int(db.scalar(select(func.count()).select_from(ContentItem).where(ContentItem.workspace_id == workspace.id, ContentItem.status == content_consts.CONTENT_GENERATING)) or 0)
        room = min(PRODUCE_PER_RUN, content_consts.MAX_PRODUCING - producing)
        if room <= 0:
            continue
        topics = db.scalars(
            select(Topic)
            .where(Topic.workspace_id == workspace.id, Topic.status == consts.TOPIC_PLANNED, Topic.content_id.is_(None), Topic.planned_date <= deadline)
            .order_by(Topic.planned_date, Topic.id)
            .limit(room)
        ).all()
        for topic in topics:
            try:
                with db.begin_nested():
                    item = create_item(db, workspace.id, format=topic.format, origin=content_consts.ORIGIN_PLAN, topic=topic.title, angle=topic.angle, pillar=topic.pillar, topic_id=topic.id)
                    topic.status = consts.TOPIC_USED
                    topic.content_id = item.id
                count += 1
            except AppError as exc:
                # 多半是额度用完：这个工作区后面的也做不了，留到下次
                log.info("flow_produce 跳过工作区 %s：%s", workspace.id, exc)
                break
        db.commit()
    return count


def flow_report(db: Session, now: datetime | None = None) -> int:
    """北京时间 21:00 之后，给当天有产出的工作区发一条战报站内信，每个工作区每天一条。"""
    now = now or utcnow()
    local = now.replace(tzinfo=None) + timedelta(hours=8) if now.tzinfo is None else now.astimezone(CN_TZ)
    if local.hour < REPORT_HOUR:
        return 0
    day = local.strftime("%Y-%m-%d")
    count = 0
    for _workflow, workspace in _running(db):
        report = day_report(db, workspace.id, day)
        if not (report["produced"] or report["published"] or report["replies"]):
            continue
        parts = []
        if report["produced"]:
            parts.append(f"做好 {report['produced']} 条内容")
        if report["published"]:
            parts.append(f"发出 {report['published']} 条")
        if report["replies"]:
            parts.append(f"回复 {report['replies']} 条评论")
        body = f"今天{'，'.join(parts)}。这些事要是自己做，大约要花{human_minutes(report['saved_minutes'])}（按战报页上写的估算方法）。"
        if notify.send(db, workspace.owner_id, "marketing", "今天的战报", body, f"/team?view=report&day={day}", f"flow-report:{workspace.id}:{day}"):
            count += 1
        db.commit()
    return count


def human_minutes(minutes: int) -> str:
    """把分钟数说成人话：不到一小时说「45 分钟」，超过的说「14 小时 27 分钟」，整小时不带分钟。前面带一个空格，接在中文后面用。"""
    total = max(0, int(minutes or 0))
    hours, rest = divmod(total, 60)
    if not hours:
        return f" {rest} 分钟"
    return f" {hours} 小时" + (f" {rest} 分钟" if rest else "")


def flow_cleanup(db: Session, now: datetime | None = None) -> int:
    """清理超过 7 天没被认领的未注册会话及其消息。"""
    return cleanup_guests(db, now)


# 任务名 → （间隔秒数，任务函数）
JOBS: dict[str, tuple[int, Callable[[Session], int]]] = {
    "flow_plan": (600, flow_plan),
    "flow_refs": (600, flow_refs),
    "flow_produce": (60, flow_produce),
    "flow_report": (600, flow_report),
    "flow_cleanup": (3600, flow_cleanup),
}
