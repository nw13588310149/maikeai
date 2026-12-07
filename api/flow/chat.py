"""一条对话里的一轮：按对话所处的阶段走访谈或日常对话（契约第 15.1、15.3、25.2 节）。

这里的函数都按「对话」工作（传进来的是对话 id），不认定它是工作区的主对话：主对话的旧接口
`/assistant/messages` 和按 id 的 `/assistant/threads/{id}/messages` 走同一个 `thread_stream`。
发消息的三种请求体（发一句、重新回答、改了重发）见 `TurnRequest`；校验分两次：流开始之前（`check_turn`，
不通过按普通错误体返回），拿到对话锁之后（`_rewind`，防止两次校验之间对话被改，不通过走 error 事件）。
"""

from __future__ import annotations

import importlib
import logging
import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from ..ai import ChatImage, ChatTurn, assistant_turn
from ..content import consts as content_consts
from ..content.assets import asset_ref, get_asset
from ..content.service import content_out, create_item
from ..core.errors import AppError, NotFound
from ..media import get_storage
from ..media.probing import extract_frames
from ..mk import aiquota
from ..mk.phase2_service import check_ai_quota
from . import consts
from .engage import sync
from .facts import facts_summary
from .interview import run_interview
from .models import BrandProfile, ChatMessage, ChatSession, Workflow
from .profile import PROFILE_KEYS, brief_from_profile
from .sessions import add_message, assistant_state, message_out, session_lock, turns_before
from .sse import encode, stream_call
from .topics import generate_and_store
from .workflow import apply_ops, read_definition, undo

log = logging.getLogger("flow.chat")

# 交给看图模型的单张图最大字节数；超了就只给名称、标签和描述
_VISION_MAX_BYTES = 5 * 1024 * 1024
# 带的视频交给看图模型时抽几帧
_VIDEO_FRAMES = 4
# 这句话没带图、但说了「这张图」时，沿用这条对话里最近一次带的图
_THIS_IMAGE_RE = re.compile(r"这张图|这几张图|这些图|刚才的图|上面的图|发来的图|这张照片|这些照片|这段视频|这个视频|刚才的视频|发来的视频")
# P4 留给助手的建任务函数：`create_for_chat(db, workspace_id, *, kind, prompt, user_id, ref_ids) -> int`（生成任务 id）
_GENERATE_MODULE = "api.content.generations"
_GENERATE_FUNC = "create_for_chat"
GENERATE_CLOSED = "生成功能还没开放"


@dataclass(frozen=True)
class TurnRequest:
    """`POST /assistant/threads/{id}/messages` 的三种请求体：发一句（可带图）、重新回答、改了重发。"""

    text: str = ""
    asset_ids: tuple[int, ...] = ()
    regenerate: bool = False
    edit_of: int | None = None

    @property
    def rewinds(self) -> bool:
        return self.regenerate or self.edit_of is not None


def locked(db: Session, session_id: int, body: Callable[[], Iterator[str]]) -> Iterator[str]:
    """拿着这条对话的锁跑完一个流。

    占锁、放锁各要写一次库，所以进来先把调用方的事务结掉；出去时（包括客户端中途断开）把没提交的丢掉再放锁。
    """
    db.commit()
    with session_lock(session_id):
        try:
            yield from body()
        finally:
            db.rollback()


def turn_stream(db: Session, session_id: int, text: str, *, workspace: Any = None, user_id: int | None = None) -> Iterator[str]:
    """处理这条对话收到的一句话。`workspace` 为空表示未注册访谈。"""
    yield from thread_stream(db, session_id, TurnRequest(text=text), workspace=workspace, user_id=user_id)


def thread_stream(db: Session, session_id: int, request: TurnRequest, *, workspace: Any = None, user_id: int | None = None) -> Iterator[str]:
    """按对话 id 跑一轮。每条对话各自一把锁，同一条对话同时只处理一个请求。"""

    def body() -> Iterator[str]:
        session = db.get(ChatSession, session_id)
        if session is None:
            raise NotFound("对话不存在", code="session_missing")
        if request.rewinds:
            _require_ready(session)
            text, attachments, user_message = _rewind(db, session, request)
            db.commit()
            yield from run_chat(db, workspace, session, text, user_id, attachments=attachments, user_message=user_message)
        elif session.phase in (consts.PHASE_INTERVIEW, consts.PHASE_CARD):
            attachments: list[dict[str, Any]] = []
            images: list[ChatImage] = []
            if request.asset_ids:
                if workspace is None:
                    raise AppError("注册后可以带图片和视频", code="guest_limit")
                attachments = _attachment_refs(db, workspace.id, request.asset_ids)
                images = _images(db, workspace.id, attachments, bool((aiquota.llm_config(db).model_vision or "").strip()))
            yield from run_interview(
                db, session, request.text, workspace.id if workspace is not None else None, guest=workspace is None, attachments=attachments, images=images
            )
        elif session.phase == consts.PHASE_BUILDING:
            raise AppError("团队正在搭建，搭好之后再聊", code="team_building", status=409)
        elif workspace is None:
            raise AppError("注册后可以继续对话", code="guest_limit")
        else:
            attachments = _attachment_refs(db, workspace.id, request.asset_ids) if request.asset_ids else []
            yield from run_chat(db, workspace, session, request.text, user_id, attachments=attachments)

    yield from locked(db, session_id, body)


# ───────── 三种请求体的校验 ─────────


def _require_ready(session: ChatSession) -> None:
    if session.phase != consts.PHASE_READY:
        raise AppError("团队搭好之后才能重新回答或修改已经发出的话", code="not_ready", status=409)


def check_turn(db: Session, session: ChatSession, workspace_id: int, request: TurnRequest) -> None:
    """流开始之前的校验：不通过直接抛错，按普通错误体返回。不改库。"""
    if request.rewinds:
        _require_ready(session)
        _rewind_plan(db, session, request)
        return
    if not request.text.strip():
        raise AppError("说点什么吧", code="invalid_text", fields={"text": "说点什么吧"})
    if request.asset_ids:
        if session.phase == consts.PHASE_BUILDING:
            raise AppError("团队正在搭建，搭好之后再聊", code="team_building", status=409)
        _attachment_refs(db, workspace_id, request.asset_ids)


def _attachment_refs(db: Session, workspace_id: int, asset_ids: tuple[int, ...]) -> list[dict[str, Any]]:
    """把要带的素材换成 AssetRef：最多 4 个，必须是本工作区没删掉的图片或视频。"""
    ids = list(dict.fromkeys(int(value) for value in asset_ids))
    if len(ids) > consts.MAX_ATTACHMENTS:
        raise AppError(f"一次最多带 {consts.MAX_ATTACHMENTS} 个图片或视频", code="too_many_attachments", fields={"asset_ids": f"最多 {consts.MAX_ATTACHMENTS} 个"})
    refs: list[dict[str, Any]] = []
    for asset_id in ids:
        try:
            asset = get_asset(db, workspace_id, asset_id)
        except NotFound as exc:
            raise AppError("有一个图片或视频已经不在素材库里了，去掉它再发", code="invalid_attachment") from exc
        if asset.kind not in (content_consts.ASSET_IMAGE, content_consts.ASSET_VIDEO):
            raise AppError("对话里只能带图片和视频", code="invalid_attachment")
        refs.append(asset_ref(asset))
    return refs


def _referenced_images(db: Session, session_id: int, before_id: int | None, text: str) -> list[dict[str, Any]]:
    """这句话没带图、但说了「这张图」：取这条对话里（before_id 之前）最近一条带图的用户消息的图。"""
    if not _THIS_IMAGE_RE.search(text or ""):
        return []
    query = select(ChatMessage).where(ChatMessage.session_id == session_id, ChatMessage.role == consts.ROLE_USER, ChatMessage.attachments.is_not(None))
    if before_id is not None:
        query = query.where(ChatMessage.id < before_id)
    row = db.scalar(query.order_by(ChatMessage.id.desc()).limit(1))
    return list(row.attachments or []) if row is not None else []


def _rewind_reason(message: ChatMessage) -> str | None:
    """这条助手消息为什么不能丢掉重来（契约第 25.2 节 cannot_rewind）；能丢返回 None。

    带生效的修改卡片的、撤销 / 暂停 / 恢复过的，都已经改了团队的设置；做了内容、提交了生成、补了选题的，重答会再做一次。
    """
    done = {step.get("key") for step in message.steps or () if isinstance(step, dict) and step.get("state") == consts.STEP_DONE}
    changed = any(isinstance(card, dict) and card.get("type") == consts.CARD_CHANGE and card.get("revision") for card in message.cards or ())
    if changed or done & set(consts.REWIND_SETTING_STEPS):
        return "这一步已经改了团队的设置，想改回去请点撤销"
    if done & set(consts.REWIND_ACTED_STEPS):
        return "这一步团队已经照着做了，不能重来。想再做一次，直接再说一遍"
    return None


def _rewind_plan(db: Session, session: ChatSession, request: TurnRequest) -> tuple[ChatMessage, list[ChatMessage]]:
    """找出要重新回答的那条用户消息和它之后要丢掉的消息；要丢的里面有不能丢的就抛 cannot_rewind。"""
    if request.regenerate:
        target = db.scalar(select(ChatMessage).where(ChatMessage.session_id == session.id, ChatMessage.role == consts.ROLE_USER).order_by(ChatMessage.id.desc()).limit(1))
        if target is None:
            raise AppError("还没有可以重新回答的话", code="nothing_to_regenerate")
    else:
        if not request.text.strip():
            raise AppError("说点什么吧", code="invalid_text", fields={"text": "说点什么吧"})
        target = db.get(ChatMessage, int(request.edit_of or 0))
        if target is None or target.session_id != session.id or target.role != consts.ROLE_USER:
            raise NotFound("这条消息不存在或已删除", code="message_missing")
    dropped = db.scalars(select(ChatMessage).where(ChatMessage.session_id == session.id, ChatMessage.id > target.id).order_by(ChatMessage.id)).all()
    for message in dropped:
        reason = _rewind_reason(message) if message.role == consts.ROLE_ASSISTANT else None
        if reason:
            raise AppError(reason, code="cannot_rewind", status=409)
    return target, list(dropped)


def _rewind(db: Session, session: ChatSession, request: TurnRequest) -> tuple[str, list[dict[str, Any]], ChatMessage]:
    """丢掉要重来的消息（真删除；消息里提到的内容、生成任务和素材不动），返回（要回答的话，它带的图，那条用户消息）。"""
    target, dropped = _rewind_plan(db, session, request)
    if dropped:
        db.execute(delete(ChatMessage).where(ChatMessage.id.in_([message.id for message in dropped])))
    if request.edit_of is not None:
        target.text = request.text.strip()
        db.flush()
        auto_title(db, session)
    db.flush()
    return target.text, list(target.attachments or []), target


def auto_title(db: Session, session: ChatSession) -> None:
    """没手动改过标题时，标题跟着第一条用户消息走（取前 16 个字；改了第一条也跟着变）。"""
    if session.title_set:
        return
    first = db.scalar(select(ChatMessage.text).where(ChatMessage.session_id == session.id, ChatMessage.role == consts.ROLE_USER).order_by(ChatMessage.id).limit(1))
    if first:
        session.title = re.sub(r"\s+", " ", first).strip()[: consts.AUTO_TITLE_CHARS]


# ───────── 日常对话 ─────────


def _brief(db: Session, workspace_id: int) -> Any:
    profile = db.scalar(select(BrandProfile).where(BrandProfile.workspace_id == workspace_id))
    return brief_from_profile({key: getattr(profile, key) for key in PROFILE_KEYS} if profile else {})


def _images(db: Session, workspace_id: int, attachments: list[dict[str, Any]], with_data: bool) -> list[ChatImage]:
    """带的图片和视频：名称、标签、描述照素材库里的；配了看图模型时再读画面（图片有缩略图用缩略图，
    视频均匀抽 _VIDEO_FRAMES 帧）。已经删掉的跳过；读不出画面的只给文字。"""
    images: list[ChatImage] = []
    storage = get_storage() if with_data else None
    for ref in attachments[: consts.MAX_ATTACHMENTS]:
        try:
            asset = get_asset(db, workspace_id, int(ref.get("id") or 0))
        except NotFound:
            continue
        data = b""
        frames: tuple[bytes, ...] = ()
        if storage is not None and asset.kind == content_consts.ASSET_VIDEO:
            try:
                frames = tuple(frame for frame in extract_frames(storage.local_path(asset.path), _VIDEO_FRAMES) if len(frame) <= _VISION_MAX_BYTES)
            except Exception:
                log.warning("视频抽帧失败 asset=%s", asset.id, exc_info=True)
                frames = ()
        elif storage is not None:
            try:
                path = Path(storage.local_path(asset.thumb_path or asset.path))
                if path.stat().st_size <= _VISION_MAX_BYTES:
                    data = path.read_bytes()
            except OSError:
                data = b""
        images.append(
            ChatImage(
                name=asset.name or "",
                description=asset.description or "",
                tags=tuple(asset.tags or ()),
                data=data,
                kind=asset.kind,
                frames=frames,
                duration_ms=int(asset.duration_ms or 0),
            )
        )
    return images


def _definition_for_model(db: Session, workspace_id: int, workflow: Workflow) -> dict[str, Any]:
    """交给模型的团队设置：只给五个阶段（修改指令的白名单就在这里），不给员工和节点的细节。"""
    definition = read_definition(db, workspace_id, workflow.definition)
    return {"version": definition.get("version", 1), "stages": definition.get("stages", [])}


def _step(key_label: tuple[str, str], state: str) -> dict[str, str]:
    return {"key": key_label[0], "label": key_label[1], "state": state}


def run_chat(
    db: Session,
    workspace: Any,
    session: ChatSession,
    text: str,
    user_id: int | None,
    *,
    attachments: list[dict[str, Any]] | None = None,
    user_message: ChatMessage | None = None,
) -> Iterator[str]:
    """日常对话的一轮（契约第 13.4、15.1、25.2 节）。

    额度：每轮 1；带的图片或视频真的交给了看图模型时每个另计 2。先看够不够、订阅是否有效，模型答完才记。
    `user_message` 不为空时是重新回答或改了重发：那条用户消息已经在库里，不再新落一条。
    回复边生成边送；客户端中途断开时，已经写出的部分作为一条 stopped 的助手消息落库（这一轮照常计额度，
    模型已经在答了）。修改指令和动作在回复写完之后执行，执行完先落库再推送事件，之后再断开也不回滚。
    """
    workflow = db.scalar(select(Workflow).where(Workflow.workspace_id == workspace.id))
    if workflow is None:
        raise NotFound("工作流还没有搭建", code="workflow_missing")
    attachments = list(attachments or [])
    attachments_for_model = attachments or _referenced_images(db, session.id, user_message.id if user_message is not None else None, text)
    cfg = aiquota.llm_config(db)
    vision = bool((cfg.model_vision or "").strip())
    images = _images(db, workspace.id, attachments_for_model, vision)
    seen = sum(1 for image in images if image.pictures)
    planned_units = consts.AI_UNITS_CHAT + (consts.AI_UNITS_CHAT_IMAGE * seen if vision else 0)
    # 订阅到期报 subscription_required，额度不够报 ai_quota_exceeded；都在调模型之前
    check_ai_quota(db, workspace.id, planned_units)
    brief = _brief(db, workspace.id)
    definition = _definition_for_model(db, workspace.id, workflow)
    facts = facts_summary(db, workspace, session_id=session.id)
    if user_message is None:
        user_message = add_message(db, session.id, consts.ROLE_USER, text, attachments=attachments)
        session.turns = int(session.turns or 0) + 1
        auto_title(db, session)
    db.commit()
    turns = [ChatTurn(role=item["role"], text=item["text"]) for item in turns_before(db, session.id, user_message.id, consts.HISTORY_FETCH)]
    kwargs: dict[str, Any] = {"definition": definition, "context": facts, "history": turns, "text": text}
    if images:
        kwargs["images"] = images

    sent: list[str] = []
    result = None
    try:
        for kind, value in stream_call(lambda on_delta: assistant_turn(cfg, brief, on_delta=on_delta, **kwargs)):
            if kind == "delta":
                sent.append(value)
                yield encode(consts.EVENT_DELTA, {"text": value})
            else:
                result = value
    except GeneratorExit:
        _save_stopped(db, workspace.id, session.id, "".join(sent), consts.AI_UNITS_CHAT)
        raise
    units = consts.AI_UNITS_CHAT + (consts.AI_UNITS_CHAT_IMAGE * seen if result.saw_images else 0)
    aiquota.charge(db, workspace.id, units, result.usage)

    cards: list[dict[str, Any]] = []
    steps: list[dict[str, str]] = []
    notes: list[str] = []
    created: list[Any] = []
    if result.ops:
        outcome = apply_ops(db, workspace, list(result.ops), source=consts.SOURCE_AI, user_id=user_id)
        if outcome.applied or outcome.rejected:
            cards.append({
                "type": consts.CARD_CHANGE,
                "revision": outcome.revision.revision if outcome.revision else None,
                "summary": outcome.revision.summary if outcome.revision else "",
                "rejected": [item["reason"] for item in outcome.rejected],
            })
            steps.append(_step(consts.CHAT_STEP_APPLY, consts.STEP_DONE if outcome.revision else consts.STEP_FAILED))
        if outcome.rejected:
            notes.append("有几项没有改动，原因写在下面的卡片里。")
    for action in result.actions:
        if not isinstance(action, dict):
            continue
        label = _action_step(action)
        try:
            # 每个动作一个保存点：这一个没做成只回滚它自己，前面的照常生效
            with db.begin_nested():
                done = _run_action(db, workspace, workflow, action, text, user_id, attachments_for_model)
        except AppError as exc:
            notes.append(exc.message if exc.message == GENERATE_CLOSED else f"有一件事没做成：{exc.message}")
            if label:
                steps.append(_step(label, consts.STEP_FAILED))
            continue
        if label:
            steps.append(_step(label, consts.STEP_DONE))
        if done is None:
            continue
        kind_, value = done
        if kind_ == consts.CARD_CONTENT:
            created.append(value)
            cards.append({"type": consts.CARD_CONTENT, "content_id": value.id})
        elif kind_ == consts.CARD_CHANGE:
            cards.append({"type": consts.CARD_CHANGE, "revision": value.revision, "summary": value.summary, "rejected": []})
        elif kind_ == consts.CARD_GENERATION:
            cards.append({"type": consts.CARD_GENERATION, "generation_id": int(value)})

    reply = result.reply + ("\n\n" + "\n".join(notes) if notes else "")
    usage = {"model": result.model, "units": units, "tokens_in": result.usage.tokens_in, "tokens_out": result.usage.tokens_out}
    message = add_message(db, session.id, consts.ROLE_ASSISTANT, reply, cards=cards, usage=usage, steps=steps, suggestions=list(result.suggestions)[:3])
    db.commit()
    for step in steps:
        yield encode(consts.EVENT_STEP, step)
    if notes:
        yield encode(consts.EVENT_DELTA, {"text": "\n\n" + "\n".join(notes)})
    for item in created:
        yield encode(consts.EVENT_CONTENT, {"content": content_out(db, item)})
    yield encode(consts.EVENT_STATE, assistant_state(db, session, workspace.id))
    yield encode(consts.EVENT_MESSAGE, {"message": message_out(message)})


def _save_stopped(db: Session, workspace_id: int, session_id: int, text: str, units: int) -> None:
    """客户端断开了：已经写出的部分落库，标 stopped。模型已经在答了，这一轮照常计额度。"""
    try:
        db.rollback()
        add_message(db, session_id, consts.ROLE_ASSISTANT, text, usage={"model": "", "units": units}, stopped=True)
        aiquota.charge(db, workspace_id, units)
        db.commit()
    except Exception:
        # 收尾时库出了问题不能再往外抛（外面是 GeneratorExit）；记日志，锁照常在 locked 里放掉
        db.rollback()
        log.exception("停下的回复没能落库（对话 %s）", session_id)


def _action_step(action: dict[str, Any]) -> tuple[str, str] | None:
    kind = action.get("action")
    if kind == consts.ACTION_GENERATE:
        return consts.CHAT_STEP_GENERATE_VIDEO if action.get("kind") == "video" else consts.CHAT_STEP_GENERATE_IMAGE
    return {
        consts.ACTION_PAUSE: consts.CHAT_STEP_PAUSE,
        consts.ACTION_RESUME: consts.CHAT_STEP_RESUME,
        consts.ACTION_PLAN_TOPICS: consts.CHAT_STEP_TOPICS,
        consts.ACTION_CREATE_CONTENT: consts.CHAT_STEP_CREATE,
        consts.ACTION_UNDO: consts.CHAT_STEP_UNDO,
    }.get(kind)


def _run_action(db: Session, workspace: Any, workflow: Workflow, action: dict[str, Any], text: str, user_id: int | None, attachments: list[dict[str, Any]]) -> tuple[str, Any] | None:
    """执行模型提出的一个动作（契约第 15.3、25.2 节）。不认识的动作直接忽略。返回（卡片类型，对应的东西）或 None。"""
    kind = action.get("action")
    if kind == consts.ACTION_PAUSE:
        workflow.status = consts.WORKFLOW_PAUSED
        sync(db, workspace, workflow)
    elif kind == consts.ACTION_RESUME:
        workflow.status = consts.WORKFLOW_ACTIVE
        sync(db, workspace, workflow)
    elif kind == consts.ACTION_PLAN_TOPICS:
        generate_and_store(db, workspace)
    elif kind == consts.ACTION_UNDO:
        _workflow, revision = undo(db, workspace)
        return consts.CARD_CHANGE, revision
    elif kind == consts.ACTION_CREATE_CONTENT:
        content_format = str(action.get("format") or content_consts.FORMAT_IMAGE_TEXT)
        if content_format not in content_consts.FORMATS:
            content_format = content_consts.FORMAT_IMAGE_TEXT
        # 这句话带的图（或说了「这张图」时最近一次带的图）交给创作用上；AI 视频用不上素材
        asset_ids = [int(ref["id"]) for ref in attachments if ref.get("id")] if content_format != content_consts.FORMAT_AI_VIDEO else []
        item = create_item(db, workspace.id, format=content_format, origin=content_consts.ORIGIN_CHAT, topic=str(action.get("topic") or "").strip()[:300], instruction=text, asset_ids=asset_ids, user_id=user_id)
        return consts.CARD_CONTENT, item
    elif kind == consts.ACTION_GENERATE:
        generation_id = start_generation(db, workspace, action, user_id, attachments)
        return consts.CARD_GENERATION, generation_id
    else:
        log.info("忽略不认识的动作：%s", kind)
    return None


def start_generation(db: Session, workspace: Any, action: dict[str, Any], user_id: int | None, attachments: list[dict[str, Any]]) -> int:
    """助手里的 generate 动作：按契约第 27 节的默认参数建一条生成任务，返回任务 id。

    建任务的函数由生成任务那一块（P4）提供；还没有时抛「生成功能还没开放」，这一步记为没做成，不当成出错。
    """
    kind = "video" if action.get("kind") == "video" else "image"
    prompt = re.sub(r"\s+", " ", str(action.get("prompt") or "")).strip()[:800]
    if not prompt:
        raise AppError("没说清要生成什么样的画面", code="bad_params")
    try:
        module = importlib.import_module(_GENERATE_MODULE)
    except ImportError:
        module = None
    create = getattr(module, _GENERATE_FUNC, None) if module is not None else None
    if create is None:
        raise AppError(GENERATE_CLOSED, code="not_open")
    ref_ids = [int(ref["id"]) for ref in attachments if ref.get("id")]
    return int(create(db, workspace.id, kind=kind, prompt=prompt, user_id=user_id, ref_ids=ref_ids))
