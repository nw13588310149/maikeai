"""助手的多个对话（契约第 25.2 节）：列表、新建、取状态、改名、删除、发消息。

主对话就是原来那一条会话（kind=main，访谈、定位卡、搭建都在这里）；团队搭好之后另开的是 kind=thread，阶段固定 ready。
`last_text` 现算不存：取这条对话里最后一条有正文的消息。重新回答、改了重发、删消息之后不用另外维护一份摘要。
"""

from __future__ import annotations

import re
from typing import Any

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from ..core.db import get_db, utcnow
from ..core.errors import AppError, NotFound
from ..core.security import current_user
from ..core.util import iso
from ..models import User, Workspace
from ..workspaces.deps import current_workspace
from ..workspaces.service import require_active
from . import consts
from .chat import TurnRequest, check_turn, thread_stream
from .models import ChatMessage, ChatSession
from .sessions import assistant_state, ensure_main, session_lock
from .sse import STREAM_HEADERS, safe_stream

router = APIRouter(prefix="/api/v1", tags=["flow"])

_MARKDOWN_LINK_RE = re.compile(r"\[([^\]]*)\]\([^)]*\)")
_MARKDOWN_MARKS_RE = re.compile(r"[*_`#>|]")


class ThreadIn(BaseModel):
    title: str | None = Field(default=None, max_length=200)


class RenameIn(BaseModel):
    title: str = Field(max_length=200)


class ThreadMessageIn(BaseModel):
    """三选一：{text, asset_ids?}、{regenerate: true}、{text, edit_of}。"""

    text: str | None = Field(default=None, max_length=consts.MESSAGE_MAX_CHARS)
    asset_ids: list[int] = Field(default_factory=list, max_length=20)
    regenerate: bool = False
    edit_of: int | None = None


def plain_text(markdown: str) -> str:
    """把 Markdown 压成一行纯文字（对话列表里的摘要用）。"""
    text = _MARKDOWN_LINK_RE.sub(r"\1", markdown or "")
    text = _MARKDOWN_MARKS_RE.sub(" ", text)
    text = re.sub(r"^\s*(?:[-+]|\d+\.)\s+", "", text, flags=re.MULTILINE)
    return re.sub(r"\s+", " ", text).strip()


def _last_texts(db: Session, session_ids: list[int]) -> dict[int, str]:
    """每条对话最后一句有正文的话。停下来还没写出字的空消息、搭建进度往前找。"""
    out: dict[int, str] = {}
    if not session_ids:
        return out
    rows = db.execute(
        select(ChatMessage.session_id, ChatMessage.text)
        .where(ChatMessage.session_id.in_(session_ids), ChatMessage.text != "")
        .order_by(ChatMessage.session_id, ChatMessage.id.desc())
    ).all()
    for session_id, text in rows:
        if session_id in out:
            continue
        line = plain_text(text)
        if line:
            out[session_id] = line[: consts.LAST_TEXT_CHARS]
    return out


def thread_out(session: ChatSession, last_text: str = "") -> dict[str, Any]:
    is_main = session.kind == consts.SESSION_MAIN
    title = session.title or (consts.MAIN_TITLE if is_main else consts.NEW_TITLE)
    return {
        "id": session.id,
        "title": title,
        "is_main": is_main,
        "phase": session.phase,
        "last_text": last_text,
        "updated_at": iso(session.updated_at),
    }


def list_threads(db: Session, workspace_id: int) -> list[dict[str, Any]]:
    """主对话排第一，其余按 updated_at 倒序。"""
    main = ensure_main(db, workspace_id)
    rest = db.scalars(
        select(ChatSession)
        .where(ChatSession.workspace_id == workspace_id, ChatSession.kind == consts.SESSION_THREAD)
        .order_by(ChatSession.updated_at.desc(), ChatSession.id.desc())
    ).all()
    sessions = [main, *rest]
    texts = _last_texts(db, [session.id for session in sessions])
    return [thread_out(session, texts.get(session.id, "")) for session in sessions]


def get_thread(db: Session, workspace_id: int, thread_id: int) -> ChatSession:
    session = db.get(ChatSession, thread_id)
    if session is None or session.workspace_id != workspace_id or session.kind not in consts.WORKSPACE_KINDS:
        raise NotFound("这条对话不存在或已删除", code="thread_missing")
    return session


def _title(raw: str | None) -> str:
    title = re.sub(r"\s+", " ", raw or "").strip()
    if not 1 <= len(title) <= consts.THREAD_TITLE_MAX:
        message = f"标题要 1 到 {consts.THREAD_TITLE_MAX} 个字"
        raise AppError(message, code="invalid_title", fields={"title": message})
    return title


def create_thread(db: Session, workspace_id: int, title: str | None = None) -> ChatSession:
    main = ensure_main(db, workspace_id)
    if main.phase != consts.PHASE_READY:
        raise AppError("先把团队搭好，再开新的对话", code="team_not_ready", status=409)
    total = db.scalar(select(func.count()).select_from(ChatSession).where(ChatSession.workspace_id == workspace_id, ChatSession.kind.in_(consts.WORKSPACE_KINDS))) or 0
    if int(total) >= consts.THREAD_LIMIT:
        raise AppError(f"最多保留 {consts.THREAD_LIMIT} 条对话，先删掉几条不用的", code="thread_limit", status=409)
    named = title is not None and title.strip() != ""
    session = ChatSession(
        workspace_id=workspace_id,
        kind=consts.SESSION_THREAD,
        phase=consts.PHASE_READY,
        profile={},
        title=_title(title) if named else "",
        title_set=named,
    )
    db.add(session)
    db.flush()
    db.add(ChatMessage(session_id=session.id, role=consts.ROLE_ASSISTANT, text=consts.THREAD_OPENING, cards=[]))
    db.flush()
    return session


def _stream(factory) -> StreamingResponse:
    return StreamingResponse(safe_stream(factory), media_type="text/event-stream", headers=STREAM_HEADERS)


@router.get("/assistant/threads")
def threads(ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    out = list_threads(db, ws.id)
    db.commit()
    return out


@router.post("/assistant/threads")
def new_thread(body: ThreadIn, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)) -> dict[str, Any]:
    require_active(db, ws)
    session = create_thread(db, ws.id, body.title)
    db.commit()
    return assistant_state(db, session, ws.id)


@router.get("/assistant/threads/{thread_id}")
def thread_state(thread_id: int, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)) -> dict[str, Any]:
    return assistant_state(db, get_thread(db, ws.id, thread_id), ws.id)


@router.put("/assistant/threads/{thread_id}")
def rename_thread(thread_id: int, body: RenameIn, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)) -> dict[str, Any]:
    require_active(db, ws)
    session = get_thread(db, ws.id, thread_id)
    session.title = _title(body.title)
    session.title_set = True
    session.updated_at = utcnow()
    db.commit()
    return thread_out(session, _last_texts(db, [session.id]).get(session.id, ""))


@router.delete("/assistant/threads/{thread_id}")
def remove_thread(thread_id: int, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)) -> dict[str, bool]:
    """删对话连同消息一起删；消息里提到的内容、生成任务和素材不动。正在回复的对话等这一轮结束再删。"""
    session = get_thread(db, ws.id, thread_id)
    if session.kind == consts.SESSION_MAIN:
        raise AppError("主对话不能删，团队就是在这里搭起来的", code="main_thread")
    session_id = session.id
    db.commit()
    with session_lock(session_id, wait=0):
        db.execute(delete(ChatMessage).where(ChatMessage.session_id == session_id))
        db.execute(delete(ChatSession).where(ChatSession.id == session_id))
        db.commit()
    return {"ok": True}


@router.post("/assistant/threads/{thread_id}/messages")
def thread_messages(
    thread_id: int,
    body: ThreadMessageIn,
    ws: Workspace = Depends(current_workspace),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
) -> StreamingResponse:
    session = get_thread(db, ws.id, thread_id)
    request = TurnRequest(text=(body.text or "").strip(), asset_ids=tuple(body.asset_ids), regenerate=bool(body.regenerate), edit_of=body.edit_of)
    # 请求体不对、不能重来、图不能用：流开始之前按普通错误体返回。额度不够、订阅到期按第 15.1 节走流里的 error 事件
    check_turn(db, session, ws.id, request)
    db.commit()
    session_id, user_id = session.id, user.id
    return _stream(lambda: thread_stream(db, session_id, request, workspace=ws, user_id=user_id))


all_routers = [router]
