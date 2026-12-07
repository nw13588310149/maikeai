"""搭建团队（`POST /assistant/start`，契约第 15.3 节）：保存定位 → 建工作流 → 排本周选题 → 写 3 条见面礼图文 → 安排配图。"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..ai import plan_workflow, write_post
from ..content import consts as content_consts
from ..content.models import ContentItem
from ..content.service import content_out, create_item, post_risk
from ..core.errors import AppError
from ..mk.aiquota import llm_config
from . import consts
from .engage import sync
from .models import BrandProfile, ChatMessage, ChatSession, Topic, Workflow
from .profile import PROFILE_KEYS, brief_from_profile, save_brand_profile
from .sessions import add_message, assistant_state, message_out
from .sse import encode
from .topics import generate_and_store, mark_gift
from .workflow import create_workflow, normalize, stage_map

log = logging.getLogger("flow.build")

STEP_LABELS = dict(consts.BUILD_STEPS)


BUILD_SUGGESTIONS = ["团队现在怎么设置的", "怎么接账号"]


def _progress(db: Session, session: ChatSession) -> ChatMessage:
    """搭建的进度落在主对话的一条助手消息上（契约第 25.2 节）：还没有正文、带着步骤的那一条。

    中途断开或失败后再搭，沿用同一条，做过的步骤留在上面；全部做完时补上正文和卡片。
    """
    keys = {key for key, _label in consts.BUILD_STEPS}
    last = db.scalar(select(ChatMessage).where(ChatMessage.session_id == session.id, ChatMessage.role == consts.ROLE_ASSISTANT).order_by(ChatMessage.id.desc()).limit(1))
    if last is not None and not last.text and last.steps is not None and all(step.get("key") in keys for step in last.steps):
        return last
    progress = add_message(db, session.id, consts.ROLE_ASSISTANT, "")
    progress.steps = []
    db.flush()
    return progress


def _mark(db: Session, progress: ChatMessage, key: str, state: str) -> str:
    """记下一个步骤的状态（提交，刷新页面也看得到），返回要推给界面的 step 事件。"""
    step = {"key": key, "label": STEP_LABELS[key], "state": state}
    steps = [item for item in progress.steps or [] if item.get("key") != key]
    order = [item for item, _label in consts.BUILD_STEPS]
    steps.append(step)
    progress.steps = sorted(steps, key=lambda item: order.index(item["key"]))
    db.commit()
    return encode(consts.EVENT_STEP, step)


def _fail_running(progress: ChatMessage) -> None:
    """搭建停在半路：正在做的那一步记成没做完（failed），界面据此显示「接着搭」。"""
    progress.steps = [{**item, "state": consts.STEP_FAILED} if item.get("state") == consts.STEP_RUNNING else item for item in progress.steps or []]


def suggested_definition(plan: dict[str, Any]) -> dict[str, Any]:
    """把模型给的起步安排放到各自的阶段里：内容方向和每周条数归策划，形式归创作，发布时间归发布，关键词归获客。"""
    return {
        "stages": [
            {"type": consts.STAGE_PLAN, "pillars": plan.get("pillars"), "topics_per_week": plan.get("topics_per_week")},
            {"type": consts.STAGE_CREATE, "formats": plan.get("formats")},
            {"type": consts.STAGE_PUBLISH, "slots": plan.get("slots")},
            {"type": consts.STAGE_ENGAGE, "keywords": plan.get("keywords")},
        ]
    }


def write_gift_post(db: Session, workspace: Any, topic: Topic, n_images: int) -> ContentItem:
    """给一个见面礼选题写好文案，建一条内容（配图和封面由媒体任务接着做）。见面礼不计额度。"""
    profile = db.scalar(select(BrandProfile).where(BrandProfile.workspace_id == workspace.id))
    brief = brief_from_profile({key: getattr(profile, key) for key in PROFILE_KEYS} if profile else {})
    draft = write_post(llm_config(db), brief, topic=topic.title, angle=topic.angle, pillar=topic.pillar, n_images=n_images, platform="xhs", risk=post_risk(db))
    item = create_item(
        db,
        workspace.id,
        format=content_consts.FORMAT_IMAGE_TEXT,
        origin=content_consts.ORIGIN_GIFT,
        topic=topic.title,
        angle=topic.angle,
        pillar=topic.pillar,
        topic_id=topic.id,
        draft=draft,
    )
    topic.content_id = item.id
    topic.status = consts.TOPIC_USED
    db.flush()
    return item


def build_stream(db: Session, workspace: Any, session_id: int) -> Iterator[str]:
    """按真实完成情况一步步搭建。每一步做完就提交，中途断开后再调一次从没做完的步骤接着做。"""
    session = db.get(ChatSession, session_id)
    if session is None:
        raise AppError("会话不存在", code="session_missing", status=404)
    if session.phase == consts.PHASE_READY:
        yield encode(consts.EVENT_STATE, assistant_state(db, session, workspace.id))
        return
    if session.phase not in (consts.PHASE_CARD, consts.PHASE_BUILDING):
        raise AppError("请先完成品牌定位", code="profile_missing", status=409)
    session.phase = consts.PHASE_BUILDING
    progress = _progress(db, session)
    progress_id = progress.id
    db.commit()
    try:
        profile = db.scalar(select(BrandProfile).where(BrandProfile.workspace_id == workspace.id))
        if profile is None:
            yield _mark(db, progress, "profile", consts.STEP_RUNNING)
            value = dict(session.profile or {})
            save_brand_profile(db, workspace.id, value, value.get("card"))
            yield _mark(db, progress, "profile", consts.STEP_DONE)

        workflow = db.scalar(select(Workflow).where(Workflow.workspace_id == workspace.id))
        if workflow is None:
            yield _mark(db, progress, "workflow", consts.STEP_RUNNING)
            plan, _usage = plan_workflow(llm_config(db), brief_from_profile(session.profile), (session.profile or {}).get("card") or {})
            workflow = create_workflow(db, workspace, normalize(suggested_definition(plan)))
            sync(db, workspace, workflow)
            yield _mark(db, progress, "workflow", consts.STEP_DONE)

        if workflow.gift_state != consts.GIFT_DONE:
            # 选题：不够一周的量就补齐（重试时已经排好的不会重复排）
            yield _mark(db, progress, "topics", consts.STEP_RUNNING)
            generate_and_store(db, workspace, charge_units=False)
            yield _mark(db, progress, "topics", consts.STEP_DONE)

            yield _mark(db, progress, "write", consts.STEP_RUNNING)
            workflow.gift_state = consts.GIFT_RUNNING
            n_images = int(stage_map(normalize(workflow.definition))[consts.STAGE_CREATE]["images_per_post"])
            for topic in mark_gift(db, workspace.id):
                if topic.content_id:
                    continue
                item = write_gift_post(db, workspace, topic, n_images)
                # 写好一条提交一条、推送一条：断开重来时不会重写，界面上也是一条条出现
                db.commit()
                yield encode(consts.EVENT_CONTENT, {"content": content_out(db, item)})
            yield _mark(db, progress, "write", consts.STEP_DONE)

            # 配图和封面在建内容时已经排进媒体任务，这一步是如实告诉商家「图还在后面做」
            yield _mark(db, progress, "images", consts.STEP_RUNNING)
            workflow.gift_state = consts.GIFT_DONE
            yield _mark(db, progress, "images", consts.STEP_DONE)

        session.phase = consts.PHASE_READY
        content_ids = [int(value) for value in db.scalars(select(ContentItem.id).where(ContentItem.workspace_id == workspace.id, ContentItem.origin == content_consts.ORIGIN_GIFT).order_by(ContentItem.id).limit(consts.GIFT_POSTS)).all()]
        topic_count = db.scalar(select(func.count()).select_from(Topic).where(Topic.workspace_id == workspace.id)) or 0
        progress.text = f"团队搭好了：策划排好了本周 {int(topic_count)} 个选题，创作写好了 {len(content_ids)} 条见面礼图文，配图正在做，做好后会放到「等你拍板」。"
        progress.cards = [{"type": consts.CARD_TEAM, "revision": workflow.revision}, {"type": consts.CARD_GIFT, "content_ids": content_ids, "topic_count": int(topic_count)}, {"type": consts.CARD_CHECKLIST}]
        progress.usage = {"model": "", "units": 0}
        progress.suggestions = list(BUILD_SUGGESTIONS)
        db.commit()
        yield encode(consts.EVENT_STATE, assistant_state(db, session, workspace.id))
        yield encode(consts.EVENT_MESSAGE, {"message": message_out(progress)})
    except GeneratorExit:
        # 客户端断开：做完的步骤都已经提交；停在半路的那一步记成没做完，阶段留在 building，重进时显示「接着搭」
        db.rollback()
        _settle_progress(db, progress_id)
        raise
    except Exception as exc:
        # 哪一步出的错要留在日志里；给商家的只是一句能照做的话
        log.exception("搭建团队失败（工作区 %s）", workspace.id)
        db.rollback()
        _settle_progress(db, progress_id)
        session = db.get(ChatSession, session_id)
        if session is not None:
            session.phase = consts.PHASE_CARD
            db.commit()
        code = getattr(exc, "code", "") if isinstance(exc, AppError) else ""
        yield encode(consts.EVENT_ERROR, {"code": code or "build_failed", "message": "团队搭建没有完成，请再点一次，会从没做完的地方接着做"})


def _settle_progress(db: Session, progress_id: int) -> None:
    try:
        progress = db.get(ChatMessage, progress_id)
        if progress is not None:
            _fail_running(progress)
            db.commit()
    except Exception:
        db.rollback()
        log.exception("搭建进度没能记下（消息 %s）", progress_id)
