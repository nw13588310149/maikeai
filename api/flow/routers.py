"""助手、未注册访谈、团队、工作流、定位和选题路由（契约第 15.2–15.5 节）。

这些路由只负责控制面编排和状态返回，模型输出必须经过 workflow.apply_ops 校验，
不可逆的发布、回复和私信继续留在各自的明确操作入口。
写接口需要有效订阅；订阅到期后仍允许读和暂停工作流。
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..ai import AiError, build_brand_card
from ..content import consts as content_consts
from ..core import site
from ..core.db import get_db
from ..core.errors import AppError, NotFound, TooMany
from ..core.ratelimit import limiter
from ..core.security import client_ip, current_user
from ..mk import aiquota
from ..mk.phase2_service import check_ai_quota
from ..models import User, Workspace
from ..workspaces.deps import current_workspace
from ..workspaces.service import require_active
from . import consts
from .build import build_stream
from .chat import locked, turn_stream
from .engage import sync
from .models import BrandProfile, Topic, Workflow, WorkflowRevision
from .profile import PROFILE_KEYS, brief_from_profile, profile_out
from .sessions import assistant_state, checklist, claim_guest, create_guest, ensure_main, get_guest, guest_sessions_today, user_message_count
from .sse import STREAM_HEADERS, safe_stream
from .team import team_out
from .threads import router as threads_router
from .topics import create_topic, delete_topic, generate_and_store, today_beijing, topic_out, update_topic
from .workflow import apply_ops, revision_out, undo, workflow_out

router = APIRouter(prefix="/api/v1", tags=["flow"])


class MessageIn(BaseModel):
    text: str = Field(min_length=1, max_length=consts.MESSAGE_MAX_CHARS)


class ClaimIn(BaseModel):
    guest_token: str = Field(min_length=1, max_length=80)


class OpsIn(BaseModel):
    ops: list[dict[str, Any]] = Field(default_factory=list, max_length=50)


class ProfileIn(BaseModel):
    brand_name: str | None = None
    industry: str | None = None
    offering: str | None = None
    audience: str | None = None
    selling_points: str | None = None
    tone: str | None = None
    goal: str | None = None
    platforms: list[str] | None = None
    region: str | None = None


class TopicIn(BaseModel):
    title: str = Field(min_length=1, max_length=120)
    angle: str = Field(default="", max_length=300)
    pillar: str = Field(default="", max_length=40)
    format: str = Field(default=content_consts.FORMAT_IMAGE_TEXT, max_length=16)
    planned_date: str = Field(min_length=10, max_length=10)


class TopicEditIn(BaseModel):
    title: str | None = Field(default=None, max_length=120)
    angle: str | None = Field(default=None, max_length=300)
    pillar: str | None = Field(default=None, max_length=40)
    format: str | None = Field(default=None, max_length=16)
    planned_date: str | None = Field(default=None, max_length=10)


def _stream(factory) -> StreamingResponse:
    return StreamingResponse(safe_stream(factory), media_type="text/event-stream", headers=STREAM_HEADERS)


def _workflow(db: Session, ws: Workspace) -> Workflow:
    workflow = db.scalar(select(Workflow).where(Workflow.workspace_id == ws.id))
    if workflow is None:
        raise NotFound("工作流还没有搭建", code="workflow_missing")
    return workflow


def _profile(db: Session, ws: Workspace) -> BrandProfile:
    profile = db.scalar(select(BrandProfile).where(BrandProfile.workspace_id == ws.id))
    if profile is None:
        raise NotFound("还没有品牌定位，先在助手里聊几句", code="profile_missing")
    return profile


# ───────── 未注册访谈（不需要登录） ─────────


@router.post("/guest/sessions")
def guest_create(request: Request, db: Session = Depends(get_db)) -> dict[str, Any]:
    settings = site.get(db, "assistant")
    if not settings.get("guest_enabled", True):
        raise AppError("请先注册再开始对话", code="guest_disabled", status=403)
    ip = client_ip(request)
    limiter.hit(f"guest-session:{ip}", int(settings.get("guest_sessions_per_ip_hour", 5) or 1), 3600, "开始得太频繁了，稍后再试")
    if guest_sessions_today(db) >= int(settings.get("guest_sessions_per_day", 500) or 0):
        raise TooMany("今天体验的人太多了，注册后可以直接开始")
    token, session = create_guest(db, ip)
    db.commit()
    return {"token": token, "state": assistant_state(db, session)}


@router.get("/guest/sessions/{token}")
def guest_state(token: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    return assistant_state(db, get_guest(db, token))


@router.post("/guest/sessions/{token}/messages")
def guest_messages(token: str, body: MessageIn, db: Session = Depends(get_db)) -> StreamingResponse:
    session = get_guest(db, token)
    limit = int(site.get(db, "assistant").get("guest_messages_per_session", 20) or 0)
    if user_message_count(db, session.id) >= limit:
        raise AppError("注册后可以继续对话", code="guest_limit")
    session_id = session.id
    return _stream(lambda: turn_stream(db, session_id, body.text))


# ───────── 助手 ─────────


@router.get("/assistant")
def get_assistant(ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)) -> dict[str, Any]:
    session = ensure_main(db, ws.id)
    db.commit()
    return assistant_state(db, session, ws.id)


@router.post("/assistant/claim")
def assistant_claim(body: ClaimIn, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)) -> dict[str, Any]:
    claimed, session = claim_guest(db, ws.id, body.guest_token)
    db.commit()
    return {"claimed": claimed, "state": assistant_state(db, session, ws.id)}


@router.post("/assistant/messages")
def assistant_messages(body: MessageIn, ws: Workspace = Depends(current_workspace), user: User = Depends(current_user), db: Session = Depends(get_db)) -> StreamingResponse:
    session = ensure_main(db, ws.id)
    db.commit()
    session_id, user_id = session.id, user.id
    return _stream(lambda: turn_stream(db, session_id, body.text, workspace=ws, user_id=user_id))


@router.post("/assistant/start")
def start_assistant(ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)) -> StreamingResponse:
    require_active(db, ws)
    session = ensure_main(db, ws.id)
    db.commit()
    if session.phase == consts.PHASE_INTERVIEW:
        raise AppError("请先完成品牌定位", code="profile_missing", status=409)
    session_id = session.id
    return _stream(lambda: locked(db, session_id, lambda: build_stream(db, ws, session_id)))


@router.get("/checklist")
def get_checklist(ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)) -> dict[str, Any]:
    return checklist(db, ws.id)


# ───────── 品牌定位 ─────────


@router.get("/profile")
def get_profile(ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)) -> dict[str, Any]:
    return profile_out(_profile(db, ws))


@router.put("/profile")
def put_profile(body: ProfileIn, ws: Workspace = Depends(current_workspace), user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict[str, Any]:
    """改定位字段：和对话里改走同一个 apply_ops，生成一个版本，可以撤销。"""
    require_active(db, ws)
    _profile(db, ws)
    ops = [{"op": "set", "path": f"profile.{key}", "value": value} for key, value in body.model_dump(exclude_unset=True).items() if value is not None]
    if ops:
        result = apply_ops(db, ws, ops, source=consts.SOURCE_USER, user_id=user.id)
        if result.rejected:
            db.rollback()
            raise AppError(result.rejected[0]["reason"], code="invalid_profile")
        db.commit()
    return profile_out(_profile(db, ws))


@router.post("/profile/card")
def new_profile_card(ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)) -> dict[str, Any]:
    """按现在的定位字段重新生成定位卡（10 额度；访谈里出的第一张不计）。"""
    require_active(db, ws)
    profile = _profile(db, ws)
    check_ai_quota(db, ws.id, consts.AI_UNITS_CARD)
    try:
        card, usage = build_brand_card(aiquota.llm_config(db), brief_from_profile({key: getattr(profile, key) for key in PROFILE_KEYS}))
    except AiError as exc:
        raise AppError("定位卡暂时没有生成，请稍后再试", code=exc.code, status=502) from exc
    aiquota.charge(db, ws.id, consts.AI_UNITS_CARD, usage)
    profile.card = card
    db.commit()
    return profile_out(profile)


# ───────── 团队与工作流 ─────────


@router.get("/team")
def get_team(ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)) -> dict[str, Any]:
    return team_out(db, ws)


@router.get("/workflow")
def get_workflow(ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)) -> dict[str, Any]:
    return workflow_out(db, _workflow(db, ws))


@router.get("/workflow/revisions")
def get_revisions(
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=100),
    ws: Workspace = Depends(current_workspace),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    workflow = _workflow(db, ws)
    total = db.scalar(select(func.count()).select_from(WorkflowRevision).where(WorkflowRevision.workflow_id == workflow.id)) or 0
    rows = db.scalars(
        select(WorkflowRevision).where(WorkflowRevision.workflow_id == workflow.id).order_by(WorkflowRevision.revision.desc()).offset((page - 1) * size).limit(size)
    ).all()
    return {"total": int(total), "page": page, "items": [revision_out(row) for row in rows]}


@router.post("/workflow/ops")
def workflow_ops(body: OpsIn, ws: Workspace = Depends(current_workspace), user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict[str, Any]:
    require_active(db, ws)
    result = apply_ops(db, ws, body.ops, source=consts.SOURCE_USER, user_id=user.id)
    db.commit()
    return {"workflow": workflow_out(db, result.workflow), "revision": revision_out(result.revision) if result.revision else None, "rejected": result.rejected, "team": team_out(db, ws)}


@router.post("/workflow/undo")
def workflow_undo(ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)) -> dict[str, Any]:
    require_active(db, ws)
    workflow, revision = undo(db, ws)
    db.commit()
    return {"workflow": workflow_out(db, workflow), "revision": revision_out(revision)}


def _set_status(db: Session, ws: Workspace, status: str) -> dict[str, Any]:
    workflow = _workflow(db, ws)
    workflow.status = status
    # 获客任务跟着停、跟着恢复
    sync(db, ws, workflow)
    db.commit()
    return workflow_out(db, workflow)


@router.post("/workflow/pause")
def workflow_pause(ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)) -> dict[str, Any]:
    return _set_status(db, ws, consts.WORKFLOW_PAUSED)


@router.post("/workflow/resume")
def workflow_resume(ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)) -> dict[str, Any]:
    require_active(db, ws)
    return _set_status(db, ws, consts.WORKFLOW_ACTIVE)


# ───────── 选题 ─────────


@router.get("/topics")
def get_topics(from_: str | None = Query(None, alias="from"), to: str | None = None, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    """按计划日期筛选，默认今天起 14 天。"""
    today = today_beijing()
    start = from_ or today.isoformat()
    end = to or (today + timedelta(days=14)).isoformat()
    rows = db.scalars(select(Topic).where(Topic.workspace_id == ws.id, Topic.planned_date >= start, Topic.planned_date <= end).order_by(Topic.planned_date, Topic.id)).all()
    return [topic_out(row) for row in rows]


@router.post("/topics/generate")
def generate_topics(ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    """补齐今天起 7 天的选题（10 额度；已经够了就不调模型、不计费）。"""
    require_active(db, ws)
    try:
        rows = generate_and_store(db, ws)
    except AiError as exc:
        db.rollback()
        raise AppError("选题暂时没有排出来，请稍后再试", code=exc.code, status=502) from exc
    db.commit()
    return [topic_out(row) for row in sorted(rows, key=lambda row: (row.planned_date, row.id))]


@router.post("/topics")
def add_topic(body: TopicIn, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)) -> dict[str, Any]:
    require_active(db, ws)
    return topic_out(create_topic(db, ws, body.model_dump()))


@router.put("/topics/{topic_id}")
def edit_topic(topic_id: int, body: TopicEditIn, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)) -> dict[str, Any]:
    require_active(db, ws)
    return topic_out(update_topic(db, ws, topic_id, body.model_dump(exclude_unset=True)))


@router.delete("/topics/{topic_id}")
def remove_topic(topic_id: int, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)) -> dict[str, bool]:
    delete_topic(db, ws, topic_id)
    return {"ok": True}


all_routers = [router, threads_router]
