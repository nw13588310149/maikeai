"""助手的多个对话（契约第 25.2 节）：每个接口、每个错误码，以及停止、重来、带图、上下文、事实摘要。"""

from __future__ import annotations

import threading
from datetime import timedelta

import pytest
from sqlalchemy import select

from api.ai import AssistantResult, InterviewResult, Usage
from api.content.models import Asset, ContentItem, Generation
from api.core.db import new_session, utcnow
from api.flow import sessions as flow_sessions
from api.flow.build import build_stream
from api.flow.chat import TurnRequest, locked, thread_stream
from api.flow.facts import facts_summary, fit_facts
from api.flow.models import ChatMessage, ChatSession, Workflow
from api.flow.sessions import ensure_main, main_session, session_lock
from api.flow.sse import safe_stream
from api.mk import aiquota, usage
from api.mk.models import PlatformAccount
from api.models import WorkspaceSubscription

from .mk_helpers import register_merchant
from .studio_helpers import INTERVIEW_ANSWERS, build_team, last, make_workflow, names, parse_sse, say, upload, workspace_of

THREAD_KEYS = {"id", "title", "is_main", "phase", "last_text", "updated_at"}
MESSAGE_KEYS = {"id", "role", "text", "cards", "attachments", "steps", "suggestions", "stopped", "created_at"}


def _ready(client, db, phone: str):
    """有订阅、有工作流、主对话已经是 ready 的商家（不走访谈和搭建，省时间）。"""
    user = register_merchant(client, db, phone)
    make_workflow(db, user)
    ws = workspace_of(db, user)
    assert client.get("/api/v1/assistant", headers=user["h"]).status_code == 200
    db.expire_all()
    main = main_session(db, ws.id)
    main.phase = "ready"
    db.commit()
    return user, ws


def _new_thread(client, user, **body):
    response = client.post("/api/v1/assistant/threads", headers=user["h"], json=body)
    assert response.status_code == 200, response.text
    return response.json()


def _post(client, user, thread_id: int, **body):
    return client.post(f"/api/v1/assistant/threads/{thread_id}/messages", headers=user["h"], json=body)


def _send(client, user, thread_id: int, **body):
    response = _post(client, user, thread_id, **body)
    assert response.status_code == 200, response.text
    return parse_sse(response.text)


def _error(response) -> str:
    return response.json()["error"]["code"]


def _messages(client, user, thread_id: int) -> list[dict]:
    return client.get(f"/api/v1/assistant/threads/{thread_id}", headers=user["h"]).json()["messages"]


def _per_day(db, ws) -> int:
    db.expire_all()
    definition = db.scalar(select(Workflow.definition).where(Workflow.workspace_id == ws.id))
    return next(stage for stage in definition["stages"] if stage["type"] == "publish")["per_day"]


# ───────── 列表、新建、取状态、改名、删除 ─────────


def test_list_puts_main_first_and_others_by_update_time(client, db, studio):
    user, ws = _ready(client, db, "13995000001")
    listed = client.get("/api/v1/assistant/threads", headers=user["h"]).json()
    assert len(listed) == 1 and set(listed[0]) == THREAD_KEYS
    assert listed[0]["is_main"] is True and listed[0]["title"] == "主对话" and listed[0]["phase"] == "ready"

    first = _new_thread(client, user)
    second = _new_thread(client, user, title="周末活动")
    assert first["phase"] == "ready" and [m["role"] for m in first["messages"]] == ["assistant"]
    assert set(first["messages"][0]) == MESSAGE_KEYS
    listed = client.get("/api/v1/assistant/threads", headers=user["h"]).json()
    assert [item["id"] for item in listed] == [listed[0]["id"], second["session_id"], first["session_id"]]
    assert listed[1]["title"] == "周末活动" and listed[2]["title"] == "新对话"

    # 在较早的那条里说一句：它排到前面，标题取第一句话的前 16 个字，摘要是最后一句
    _send(client, user, first["session_id"], text="帮我看看今天怎么样，顺便说说这周的情况好吗")
    listed = client.get("/api/v1/assistant/threads", headers=user["h"]).json()
    assert listed[1]["id"] == first["session_id"]
    assert listed[1]["title"] == "帮我看看今天怎么样，顺便说说这周"
    assert listed[1]["last_text"] and len(listed[1]["last_text"]) <= 60
    assert "**" not in listed[1]["last_text"]


def test_create_needs_ready_team(client, db, studio):
    user = register_merchant(client, db, "13995000002")
    client.get("/api/v1/assistant", headers=user["h"])
    refused = client.post("/api/v1/assistant/threads", headers=user["h"], json={})
    assert refused.status_code == 409 and _error(refused) == "team_not_ready"
    assert refused.json()["error"]["message"] == "先把团队搭好，再开新的对话"


def test_create_stops_at_the_thread_limit(client, db, studio, monkeypatch):
    user, ws = _ready(client, db, "13995000003")
    monkeypatch.setattr("api.flow.consts.THREAD_LIMIT", 3)
    _new_thread(client, user)
    _new_thread(client, user)
    over = client.post("/api/v1/assistant/threads", headers=user["h"], json={})
    assert over.status_code == 409 and _error(over) == "thread_limit"


def test_create_and_rename_validate_the_title(client, db, studio):
    user, ws = _ready(client, db, "13995000004")
    too_long = client.post("/api/v1/assistant/threads", headers=user["h"], json={"title": "长" * 31})
    assert too_long.status_code == 400 and _error(too_long) == "invalid_title"
    thread = _new_thread(client, user, title="  七夕  活动 ")
    renamed = client.put(f"/api/v1/assistant/threads/{thread['session_id']}", headers=user["h"], json={"title": "新名字"})
    assert renamed.status_code == 200 and set(renamed.json()) == THREAD_KEYS and renamed.json()["title"] == "新名字"
    blank = client.put(f"/api/v1/assistant/threads/{thread['session_id']}", headers=user["h"], json={"title": "   "})
    assert blank.status_code == 400 and _error(blank) == "invalid_title"
    # 手动改过名之后，标题不再跟着第一句话变
    _send(client, user, thread["session_id"], text="今天怎么样")
    listed = {item["id"]: item for item in client.get("/api/v1/assistant/threads", headers=user["h"]).json()}
    assert listed[thread["session_id"]]["title"] == "新名字"
    # 主对话也能改名
    main_id = client.get("/api/v1/assistant", headers=user["h"]).json()["session_id"]
    assert client.put(f"/api/v1/assistant/threads/{main_id}", headers=user["h"], json={"title": "开店那会儿"}).json()["title"] == "开店那会儿"


def test_create_and_rename_need_a_subscription(client, db, studio):
    user, ws = _ready(client, db, "13995000005")
    thread = _new_thread(client, user)
    sub = db.scalar(select(WorkspaceSubscription).where(WorkspaceSubscription.workspace_id == ws.id))
    sub.expire_at = utcnow() - timedelta(seconds=1)
    db.commit()
    assert _error(client.post("/api/v1/assistant/threads", headers=user["h"], json={})) == "subscription_required"
    assert _error(client.put(f"/api/v1/assistant/threads/{thread['session_id']}", headers=user["h"], json={"title": "x"})) == "subscription_required"
    # 读和删照常
    assert client.get(f"/api/v1/assistant/threads/{thread['session_id']}", headers=user["h"]).status_code == 200
    assert client.delete(f"/api/v1/assistant/threads/{thread['session_id']}", headers=user["h"]).status_code == 200
    # 发消息：按第 15.1 节在流里报错
    main_id = client.get("/api/v1/assistant", headers=user["h"]).json()["session_id"]
    events = _send(client, user, main_id, text="今天怎么样")
    assert names(events) == ["error", "done"] and last(events, "error")["code"] == "subscription_required"


def test_get_returns_state_and_hides_other_workspaces(client, db, studio):
    user, ws = _ready(client, db, "13995000006")
    other, _ = _ready(client, db, "13995000007")
    thread = _new_thread(client, user)
    state = client.get(f"/api/v1/assistant/threads/{thread['session_id']}", headers=user["h"]).json()
    assert state["session_id"] == thread["session_id"] and state["phase"] == "ready" and state["workflow"]
    main = client.get("/api/v1/assistant", headers=user["h"]).json()
    assert client.get(f"/api/v1/assistant/threads/{main['session_id']}", headers=user["h"]).json()["session_id"] == main["session_id"]
    for call in (
        lambda: client.get(f"/api/v1/assistant/threads/{thread['session_id']}", headers=other["h"]),
        lambda: client.put(f"/api/v1/assistant/threads/{thread['session_id']}", headers=other["h"], json={"title": "x"}),
        lambda: client.delete(f"/api/v1/assistant/threads/{thread['session_id']}", headers=other["h"]),
        lambda: client.post(f"/api/v1/assistant/threads/{thread['session_id']}/messages", headers=other["h"], json={"text": "在吗"}),
    ):
        response = call()
        assert response.status_code == 404 and _error(response) == "thread_missing"


def test_delete_removes_messages_but_keeps_contents(client, db, studio):
    user, ws = _ready(client, db, "13995000008")
    thread = _new_thread(client, user)
    events = _send(client, user, thread["session_id"], text="帮我写一条关于新店开业的图文")
    content_id = last(events, "content")["content"]["id"]
    main_id = client.get("/api/v1/assistant", headers=user["h"]).json()["session_id"]
    refused = client.delete(f"/api/v1/assistant/threads/{main_id}", headers=user["h"])
    assert refused.status_code == 400 and _error(refused) == "main_thread"

    assert client.delete(f"/api/v1/assistant/threads/{thread['session_id']}", headers=user["h"]).json() == {"ok": True}
    db.expire_all()
    assert db.get(ChatSession, thread["session_id"]) is None
    assert db.scalars(select(ChatMessage.id).where(ChatMessage.session_id == thread["session_id"])).all() == []
    assert db.get(ContentItem, content_id) is not None
    assert client.get(f"/api/v1/assistant/threads/{thread['session_id']}", headers=user["h"]).status_code == 404


def test_delete_waits_for_nothing_while_a_reply_is_running(client, db, studio):
    user, ws = _ready(client, db, "13995000009")
    thread = _new_thread(client, user)
    with session_lock(thread["session_id"]):
        busy = client.delete(f"/api/v1/assistant/threads/{thread['session_id']}", headers=user["h"])
    assert busy.status_code == 409 and _error(busy) == "session_busy"


# ───────── 发消息 ─────────


def test_message_in_a_thread_streams_and_stores_the_new_fields(client, db, studio):
    user, ws = _ready(client, db, "13995000010")
    thread = _new_thread(client, user)
    before = usage.read(db, ws.id, "ai_units")
    events = _send(client, user, thread["session_id"], text="每天发 2 条")
    assert "delta" in names(events) and names(events)[-2:] == ["message", "done"]
    message = last(events, "message")["message"]
    assert set(message) == MESSAGE_KEYS
    assert message["steps"] == [{"key": "apply", "label": "调整团队", "state": "done"}]
    assert message["suggestions"] and len(message["suggestions"]) <= 3 and message["stopped"] is False
    assert usage.read(db, ws.id, "ai_units") == before + 1
    assert _per_day(db, ws) == 2
    stored = _messages(client, user, thread["session_id"])
    assert stored[-1] == message and stored[-2]["role"] == "user" and stored[-2]["attachments"] == []


def test_message_body_errors_come_back_before_the_stream(client, db, studio):
    user, ws = _ready(client, db, "13995000011")
    thread = _new_thread(client, user)
    empty = _post(client, user, thread["session_id"], text="   ")
    assert empty.status_code == 400 and _error(empty) == "invalid_text"
    assert _post(client, user, thread["session_id"], text="长" * 501).status_code == 422


def test_old_assistant_messages_and_thread_endpoint_share_the_main_thread(client, db, studio):
    user, ws = _ready(client, db, "13995000012")
    main_id = client.get("/api/v1/assistant", headers=user["h"]).json()["session_id"]
    say(client, user["h"], "每天发 2 条")
    _send(client, user, main_id, text="今天怎么样")
    texts = [m["text"] for m in client.get("/api/v1/assistant", headers=user["h"]).json()["messages"] if m["role"] == "user"]
    assert texts[-2:] == ["每天发 2 条", "今天怎么样"]


def test_interview_still_works_through_the_thread_endpoint(client, db, studio):
    user = register_merchant(client, db, "13995000013")
    main_id = client.get("/api/v1/assistant", headers=user["h"]).json()["session_id"]
    for answer in INTERVIEW_ANSWERS:
        events = _send(client, user, main_id, text=answer)
    assert client.get("/api/v1/assistant", headers=user["h"]).json()["phase"] == "card"
    assert "error" not in names(events)
    # 访谈阶段不能重新回答，但可以带图片和视频
    regen = _post(client, user, main_id, regenerate=True)
    assert regen.status_code == 409 and _error(regen) == "not_ready"
    missing = _post(client, user, main_id, text="看图", asset_ids=[999999])
    assert missing.status_code == 400 and _error(missing) == "invalid_attachment"
    asset_id = upload(client, user["h"]).json()["id"]
    events = _send(client, user, main_id, text="这是我们的店面", asset_ids=[asset_id])
    assert "error" not in names(events)
    user_message = [m for m in client.get("/api/v1/assistant", headers=user["h"]).json()["messages"] if m["role"] == "user"][-1]
    assert [ref["id"] for ref in user_message["attachments"]] == [asset_id]


def test_interview_passes_images_to_the_vision_model_and_charges_for_them(client, db, studio, monkeypatch):
    user = register_merchant(client, db, "13995000091")
    ws_id = workspace_of(db, user).id
    main_id = client.get("/api/v1/assistant", headers=user["h"]).json()["session_id"]
    asset_id = upload(client, user["h"]).json()["id"]
    monkeypatch.setenv("LLM_MODEL_VISION", "vision-x")
    seen = {}

    def turn(cfg, brief, history, text, *, on_delta=None, images=()):
        seen["images"] = images
        on_delta("看到了，是一家花店")
        return InterviewResult(reply="看到了，是一家花店", brief=brief, ready=False, usage=Usage(units=1), model="vision-x", saw_images=True)

    monkeypatch.setattr("api.flow.interview.interview_turn", turn)
    before = usage.read(db, ws_id, "ai_units")
    events = _send(client, user, main_id, text="这是我们的店", asset_ids=[asset_id])
    assert "error" not in names(events)
    assert len(seen["images"]) == 1 and seen["images"][0].pictures
    assert usage.read(db, ws_id, "ai_units") == before + 2


def test_busy_thread_rejects_a_second_request_but_others_go_on(client, db, studio, monkeypatch):
    user, ws = _ready(client, db, "13995000014")
    first = _new_thread(client, user)
    second = _new_thread(client, user)
    monkeypatch.setattr("api.flow.sessions.LOCK_WAIT_SECONDS", 0.3)
    with session_lock(first["session_id"]):
        busy = _send(client, user, first["session_id"], text="在吗")
        free = _send(client, user, second["session_id"], text="在吗")
    assert names(busy) == ["error", "done"] and last(busy, "error")["code"] == "session_busy"
    assert "message" in names(free)


def test_quota_exhausted_comes_as_an_error_event(client, db, studio):
    user, ws = _ready(client, db, "13995000015")
    thread = _new_thread(client, user)
    sub = db.scalar(select(WorkspaceSubscription).where(WorkspaceSubscription.workspace_id == ws.id))
    usage.bump(db, ws.id, "ai_units", sub.ai_units - usage.read(db, ws.id, "ai_units"))
    db.commit()
    events = _send(client, user, thread["session_id"], text="今天怎么样")
    assert names(events) == ["error", "done"] and last(events, "error")["code"] == "ai_quota_exceeded"


# ───────── 重新回答、改了重发 ─────────


def test_regenerate_replaces_the_last_answer(client, db, studio):
    user, ws = _ready(client, db, "13995000016")
    thread = _new_thread(client, user)
    _send(client, user, thread["session_id"], text="今天怎么样")
    before = _messages(client, user, thread["session_id"])
    events = _send(client, user, thread["session_id"], regenerate=True)
    after = _messages(client, user, thread["session_id"])
    assert len(after) == len(before)
    assert after[-2] == before[-2]
    assert after[-1] == last(events, "message")["message"]
    assert db.scalar(select(ChatMessage.id).where(ChatMessage.session_id == thread["session_id"]).order_by(ChatMessage.id.desc()).limit(1)) == after[-1]["id"]
    assert names(events)[0] == "delta"


def test_regenerate_refuses_to_drop_a_change(client, db, studio):
    user, ws = _ready(client, db, "13995000017")
    thread = _new_thread(client, user)
    _send(client, user, thread["session_id"], text="每天发 2 条")
    refused = _post(client, user, thread["session_id"], regenerate=True)
    assert refused.status_code == 409 and _error(refused) == "cannot_rewind"
    assert refused.json()["error"]["message"] == "这一步已经改了团队的设置，想改回去请点撤销"


def test_regenerate_with_nothing_to_answer(client, db, studio):
    user, ws = _ready(client, db, "13995000018")
    thread = _new_thread(client, user)
    nothing = _post(client, user, thread["session_id"], regenerate=True)
    assert nothing.status_code == 400 and _error(nothing) == "nothing_to_regenerate"


def test_edit_rewrites_the_message_and_drops_what_followed(client, db, studio):
    user, ws = _ready(client, db, "13995000019")
    thread = _new_thread(client, user)
    _send(client, user, thread["session_id"], text="今天怎么样")
    _send(client, user, thread["session_id"], text="这周怎么样")
    messages = _messages(client, user, thread["session_id"])
    first_user = next(m for m in messages if m["role"] == "user")
    _send(client, user, thread["session_id"], text="AI 额度还剩多少", edit_of=first_user["id"])
    after = _messages(client, user, thread["session_id"])
    assert [m["role"] for m in after] == ["assistant", "user", "assistant"]
    assert after[1]["id"] == first_user["id"] and after[1]["text"] == "AI 额度还剩多少"
    assert "额度" in after[2]["text"]
    # 标题跟着改了的第一句话走
    listed = {item["id"]: item for item in client.get("/api/v1/assistant/threads", headers=user["h"]).json()}
    assert listed[thread["session_id"]]["title"] == "AI 额度还剩多少"


def test_edit_errors(client, db, studio):
    user, ws = _ready(client, db, "13995000020")
    thread = _new_thread(client, user)
    _send(client, user, thread["session_id"], text="今天怎么样")
    _send(client, user, thread["session_id"], text="每天发 2 条")
    messages = _messages(client, user, thread["session_id"])
    first_user = next(m for m in messages if m["role"] == "user")
    refused = _post(client, user, thread["session_id"], text="换个问法", edit_of=first_user["id"])
    assert refused.status_code == 409 and _error(refused) == "cannot_rewind"
    missing = _post(client, user, thread["session_id"], text="换个问法", edit_of=999999)
    assert missing.status_code == 404 and _error(missing) == "message_missing"
    assistant_id = messages[-1]["id"]
    not_user = _post(client, user, thread["session_id"], text="换个问法", edit_of=assistant_id)
    assert not_user.status_code == 404 and _error(not_user) == "message_missing"


def test_rewind_refuses_after_the_team_already_acted(client, db, studio):
    user, ws = _ready(client, db, "13995000021")
    thread = _new_thread(client, user)
    _send(client, user, thread["session_id"], text="帮我写一条关于新店开业的图文")
    refused = _post(client, user, thread["session_id"], regenerate=True)
    assert refused.status_code == 409 and _error(refused) == "cannot_rewind"
    assert "照着做了" in refused.json()["error"]["message"]


# ───────── 带图 ─────────


def test_attachments_are_checked_and_stored(client, db, studio):
    user, ws = _ready(client, db, "13995000022")
    other, _ = _ready(client, db, "13995000023")
    thread = _new_thread(client, user)
    ids = [upload(client, user["h"], name=f"店面{index}.png", data=None).json()["id"] for index in range(1)]
    foreign = upload(client, other["h"]).json()["id"]

    too_many = _post(client, user, thread["session_id"], text="看看", asset_ids=[1, 2, 3, 4, 5])
    assert too_many.status_code == 400 and _error(too_many) == "too_many_attachments"
    not_mine = _post(client, user, thread["session_id"], text="看看", asset_ids=[foreign])
    assert not_mine.status_code == 400 and _error(not_mine) == "invalid_attachment"
    db.add(Asset(workspace_id=ws.id, kind="video", source="upload", name="v.mp4", path="x/v.mp4", mime="video/mp4", size=1, width=0, height=0, duration_ms=1000, sha256="0" * 64, tags=[], description="", status="ready"))
    db.commit()
    video_id = db.scalar(select(Asset.id).where(Asset.workspace_id == ws.id, Asset.kind == "video"))
    db.add(Asset(workspace_id=ws.id, kind="audio", source="upload", name="a.mp3", path="x/a.mp3", mime="audio/mpeg", size=1, width=0, height=0, duration_ms=1000, sha256="1" * 64, tags=[], description="", status="ready"))
    db.commit()
    audio_id = db.scalar(select(Asset.id).where(Asset.workspace_id == ws.id, Asset.kind == "audio"))
    audio = _post(client, user, thread["session_id"], text="听听", asset_ids=[audio_id])
    assert audio.status_code == 400 and _error(audio) == "invalid_attachment"
    video = _send(client, user, thread["session_id"], text="这段视频怎么样", asset_ids=[video_id])
    assert "error" not in names(video)
    assert "1 段视频" in last(video, "message")["message"]["text"]

    before = usage.read(db, ws.id, "ai_units")
    events = _send(client, user, thread["session_id"], text="这张图怎么样", asset_ids=ids)
    user_message = _messages(client, user, thread["session_id"])[-2]
    assert [ref["id"] for ref in user_message["attachments"]] == ids
    assert set(user_message["attachments"][0]) >= {"id", "kind", "source", "url", "thumb_url"}
    # 没配看图模型：不报错，回复里说明没看到图片本身，只计 1
    reply = last(events, "message")["message"]["text"]
    assert "看不到图片本身" in reply
    assert usage.read(db, ws.id, "ai_units") == before + 1


def test_vision_model_sees_the_images_and_charges_for_them(client, db, studio, monkeypatch):
    user, ws = _ready(client, db, "13995000024")
    thread = _new_thread(client, user)
    asset_id = upload(client, user["h"]).json()["id"]
    monkeypatch.setenv("LLM_MODEL_VISION", "vision-x")
    seen = {}

    def turn(cfg, brief, *, definition, context, history, text, on_delta=None, images=()):
        seen["images"] = images
        on_delta("看到了")
        return AssistantResult(reply="看到了", ops=(), actions=(), usage=Usage(units=1), model="vision-x", saw_images=True)

    monkeypatch.setattr("api.flow.chat.assistant_turn", turn)
    before = usage.read(db, ws.id, "ai_units")
    _send(client, user, thread["session_id"], text="这张图怎么样", asset_ids=[asset_id])
    assert len(seen["images"]) == 1 and seen["images"][0].data and seen["images"][0].name
    assert usage.read(db, ws.id, "ai_units") == before + 1 + 2


def test_vision_model_sees_frames_of_an_attached_video(client, db, studio, monkeypatch):
    user, ws = _ready(client, db, "13995000092")
    thread = _new_thread(client, user)
    db.add(Asset(workspace_id=ws.id, kind="video", source="upload", name="店里.mp4", path="x/shop.mp4", mime="video/mp4", size=1, width=0, height=0, duration_ms=12000, sha256="2" * 64, tags=[], description="", status="ready"))
    db.commit()
    video_id = db.scalar(select(Asset.id).where(Asset.workspace_id == ws.id, Asset.kind == "video"))
    monkeypatch.setenv("LLM_MODEL_VISION", "vision-x")
    monkeypatch.setattr("api.flow.chat.extract_frames", lambda path, n: [b"\xff\xd8frame"] * n)
    seen = {}

    def turn(cfg, brief, *, definition, context, history, text, on_delta=None, images=()):
        seen["images"] = images
        on_delta("看到了")
        return AssistantResult(reply="看到了", ops=(), actions=(), usage=Usage(units=1), model="vision-x", saw_images=True)

    monkeypatch.setattr("api.flow.chat.assistant_turn", turn)
    before = usage.read(db, ws.id, "ai_units")
    _send(client, user, thread["session_id"], text="这段视频怎么样", asset_ids=[video_id])
    video = seen["images"][0]
    assert video.kind == "video" and video.duration_ms == 12000 and len(video.pictures) == 4
    assert usage.read(db, ws.id, "ai_units") == before + 1 + 2


def test_create_content_uses_the_attached_images(client, db, studio):
    user, ws = _ready(client, db, "13995000025")
    thread = _new_thread(client, user)
    asset_id = upload(client, user["h"]).json()["id"]
    events = _send(client, user, thread["session_id"], text="帮我写一条关于新店开业的图文", asset_ids=[asset_id])
    content = last(events, "content")["content"]
    row = db.get(ContentItem, content["id"])
    assert row.brief["asset_ids"] == [asset_id]


# ───────── 停止 ─────────


def test_stopping_mid_reply_keeps_the_partial_answer(client, db, studio, monkeypatch):
    user, ws = _ready(client, db, "13995000026")
    thread = _new_thread(client, user)
    release = threading.Event()

    def slow_turn(cfg, brief, *, definition, context, history, text, on_delta=None):
        on_delta("先说一半")
        release.wait(5)
        return AssistantResult(reply="先说一半，后面没说完", ops=({"op": "set", "path": "publish.per_day", "value": 3},), actions=(), usage=Usage(units=1), model="test")

    monkeypatch.setattr("api.flow.chat.assistant_turn", slow_turn)
    before = usage.read(db, ws.id, "ai_units")
    stream_db = new_session()
    try:
        stream = safe_stream(lambda: thread_stream(stream_db, thread["session_id"], TurnRequest(text="每天发 3 条"), workspace=ws, user_id=user["user"]["id"]))
        for chunk in stream:
            if parse_sse(chunk)[0][0] == "delta":
                break
        # 客户端断开：生成器被关闭，不能再往外写，也不能报 RuntimeError
        stream.close()
    finally:
        release.set()
        stream_db.close()

    messages = _messages(client, user, thread["session_id"])
    assert messages[-1]["role"] == "assistant" and messages[-1]["stopped"] is True and messages[-1]["text"] == "先说一半"
    assert messages[-2]["role"] == "user"
    # 模型已经在答了，这一轮照常计额度；还没执行的修改不做
    assert usage.read(db, ws.id, "ai_units") == before + 1
    assert _per_day(db, ws) == 1
    # 锁已经放掉，可以接着说
    assert "message" in names(_send(client, user, thread["session_id"], text="今天怎么样"))


# ───────── 搭建的步骤落在消息上 ─────────


def test_build_steps_live_on_the_message(client, db, studio):
    user = register_merchant(client, db, "13995000027")
    events = build_team(client, user["h"])
    message = last(events, "message")["message"]
    assert [(step["key"], step["state"]) for step in message["steps"]] == [(key, "done") for key in ("profile", "workflow", "topics", "write", "images")]
    stored = client.get("/api/v1/assistant", headers=user["h"]).json()["messages"]
    assert stored[-1] == message and message["suggestions"]


def test_interrupted_build_shows_where_it_stopped_and_resumes(client, db, studio):
    user = register_merchant(client, db, "13995000028")
    client.get("/api/v1/assistant", headers=user["h"])
    for answer in INTERVIEW_ANSWERS:
        say(client, user["h"], answer)
    ws = workspace_of(db, user)
    session_id = main_session(db, ws.id).id

    stream_db = new_session()
    try:
        stream = locked(stream_db, session_id, lambda: build_stream(stream_db, stream_db.get(type(ws), ws.id), session_id))
        for chunk in stream:
            name, data = parse_sse(chunk)[0]
            if name == "step" and data["key"] == "topics" and data["state"] == "running":
                break
        stream.close()
    finally:
        stream_db.close()

    state = client.get("/api/v1/assistant", headers=user["h"]).json()
    assert state["phase"] == "building"
    progress = state["messages"][-1]
    assert progress["text"] == "" and [(step["key"], step["state"]) for step in progress["steps"]] == [("profile", "done"), ("workflow", "done"), ("topics", "failed")]

    resumed = parse_sse(client.post("/api/v1/assistant/start", headers=user["h"]).text)
    assert "error" not in names(resumed)
    final = last(resumed, "message")["message"]
    assert final["id"] == progress["id"]
    assert [(step["key"], step["state"]) for step in final["steps"]] == [(key, "done") for key in ("profile", "workflow", "topics", "write", "images")]
    assert client.get("/api/v1/assistant", headers=user["h"]).json()["phase"] == "ready"


# ───────── 上下文、事实摘要、生成 ─────────


def test_follow_up_and_undo_use_the_context(client, db, studio):
    user, ws = _ready(client, db, "13995000029")
    thread = _new_thread(client, user)
    _send(client, user, thread["session_id"], text="每天发 2 条")
    more = last(_send(client, user, thread["session_id"], text="再多一条"), "message")["message"]
    assert _per_day(db, ws) == 3 and any(card["type"] == "change" for card in more["cards"])
    back = last(_send(client, user, thread["session_id"], text="改回去"), "message")["message"]
    assert _per_day(db, ws) == 2
    assert back["steps"] == [{"key": "undo", "label": "撤销上一次修改", "state": "done"}]
    assert any(card["type"] == "change" and card["revision"] for card in back["cards"])


def test_turn_gets_history_and_facts(client, db, studio, monkeypatch):
    user, ws = _ready(client, db, "13995000030")
    thread = _new_thread(client, user)
    _send(client, user, thread["session_id"], text="每天发 2 条")
    seen = {}

    def turn(cfg, brief, *, definition, context, history, text, on_delta=None):
        seen.update(context=context, history=history, definition=definition)
        on_delta("好")
        return AssistantResult(reply="好", ops=(), actions=(), usage=Usage(units=1), model="test")

    monkeypatch.setattr("api.flow.chat.assistant_turn", turn)
    _send(client, user, thread["session_id"], text="再多一条")
    assert [item.text for item in seen["history"] if item.role == "user"] == ["每天发 2 条"]
    assert seen["context"]["last_change"]["ops"][-1]["path"] == "publish.per_day"
    assert {"team", "settings", "today", "last_7_days", "pending", "accounts", "runners", "ai_units", "subscription", "risk_notice"} <= set(seen["context"])
    assert set(seen["definition"]) == {"version", "stages"}


def test_answers_come_from_real_numbers(client, db, studio):
    user, ws = _ready(client, db, "13995000031")
    thread = _new_thread(client, user)
    events = _send(client, user, thread["session_id"], text="AI 额度还剩多少")
    reply = last(events, "message")["message"]["text"]
    assert f"**{aiquota.remaining(db, ws.id) + 1}**" in reply
    risk = last(_send(client, user, thread["session_id"], text="会不会封号？"), "message")["message"]["text"]
    assert "不会封号" not in risk and "限流" in risk
    price = last(_send(client, user, thread["session_id"], text="多少钱？"), "message")["message"]["text"]
    assert "/plan" in price and not any(char.isdigit() for char in price)


def test_generate_creates_a_generation_task(client, db, studio):
    user, ws = _ready(client, db, "13995000032")
    thread = _new_thread(client, user)
    events = _send(client, user, thread["session_id"], text="生成一张图：刚出炉的面包，暖色的晨光")
    assert "error" not in names(events)
    message = last(events, "message")["message"]
    assert any(card.get("type") == "generation" for card in message["cards"])
    assert message["steps"] == [{"key": "generate", "label": "提交图片生成", "state": "done"}]
    row = db.scalar(select(Generation).where(Generation.workspace_id == ws.id).order_by(Generation.id.desc()))
    assert row is not None and row.kind == "image" and row.status == "queued"


def test_generate_calls_the_generation_feature_when_it_exists(client, db, studio, monkeypatch):
    import sys
    import types

    user, ws = _ready(client, db, "13995000033")
    thread = _new_thread(client, user)
    calls = []
    module = types.ModuleType("api.content.generations")

    def create_for_chat(db_, workspace_id, *, kind, prompt, user_id, ref_ids):
        calls.append((workspace_id, kind, prompt, ref_ids))
        return 42

    module.create_for_chat = create_for_chat
    monkeypatch.setitem(sys.modules, "api.content.generations", module)
    message = last(_send(client, user, thread["session_id"], text="帮我做个视频：早上开门，第一炉面包出炉"), "message")["message"]
    assert calls == [(ws.id, "video", "早上开门，第一炉面包出炉", [])]
    assert {"type": "generation", "generation_id": 42} in message["cards"]
    assert message["steps"] == [{"key": "generate", "label": "提交视频生成", "state": "done"}]


def test_facts_summary_uses_the_same_numbers_as_the_pages(client, db, studio):
    user, ws = _ready(client, db, "13995000034")
    facts = facts_summary(db, ws)
    report = client.get("/api/v1/report", headers=user["h"]).json()
    counts = client.get("/api/v1/contents/counts", headers=user["h"]).json()
    team = client.get("/api/v1/team", headers=user["h"]).json()
    assert facts["today"]["produced"] == report["produced"] and facts["today"]["day"] == report["day"]
    assert facts["pending"]["review"] == counts["review"]
    assert [role["status_line"] for role in facts["team"]["roles"]] == [role["status_line"] for role in team["roles"]]
    assert facts["settings"]["publish.per_day"] == 1
    assert facts["ai_units"]["left"] == aiquota.remaining(db, ws.id)
    assert facts["subscription"]["active"] is True


def test_facts_summary_is_capped(client, db, studio):
    user, ws = _ready(client, db, "13995000035")
    for index in range(60):
        db.add(PlatformAccount(workspace_id=ws.id, platform="xhs", runtime="local", label=f"账号{index}", nickname="很长的昵称" * 5, state="active"))
    db.commit()
    facts = facts_summary(db, ws, max_chars=2000)
    import json

    assert len(json.dumps(facts, ensure_ascii=False, separators=(",", ":"))) <= 2000
    assert "team" in facts
    assert fit_facts({"a": "x" * 50}, 10) == {}


# ───────── 主对话的唯一约束 ─────────


def test_two_requests_opening_the_assistant_at_once_get_one_main_thread(client, db, studio, monkeypatch):
    user = register_merchant(client, db, "13995000036")
    ws = workspace_of(db, user)
    gate = threading.Barrier(2, timeout=10)
    real = flow_sessions.main_session
    first_look: set[int] = set()

    def racing(db_, workspace_id):
        # 两个请求都先看到「还没有」，再一起去建
        ident = threading.get_ident()
        if ident not in first_look:
            first_look.add(ident)
            found = real(db_, workspace_id)
            gate.wait()
            return found
        return real(db_, workspace_id)

    monkeypatch.setattr(flow_sessions, "main_session", racing)
    results: list[int] = []

    def open_it():
        results.append(client.get("/api/v1/assistant", headers=user["h"]).status_code)

    workers = [threading.Thread(target=open_it) for _ in range(2)]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join(30)
    assert results == [200, 200]
    db.expire_all()
    mains = db.scalars(select(ChatSession).where(ChatSession.workspace_id == ws.id, ChatSession.kind == "main")).all()
    assert len(mains) == 1
    assert len(db.scalars(select(ChatMessage.id).where(ChatMessage.session_id == mains[0].id)).all()) == 1


def test_ensure_main_falls_back_to_the_one_just_created(client, db, studio, monkeypatch):
    user = register_merchant(client, db, "13995000037")
    ws = workspace_of(db, user)
    other = new_session()
    try:
        created = ensure_main(other, ws.id)
        other.commit()
        calls = iter([None])
        real = flow_sessions.main_session
        monkeypatch.setattr(flow_sessions, "main_session", lambda db_, wid: next(calls, None) or real(db_, wid))
        assert ensure_main(db, ws.id).id == created.id
    finally:
        other.close()


@pytest.mark.parametrize("kind", ["main"])
def test_partial_unique_index_allows_many_threads(db, kind):
    for _ in range(3):
        db.add(ChatSession(workspace_id=99, kind="thread", phase="ready", profile={}))
    db.add(ChatSession(workspace_id=99, kind=kind, phase="ready", profile={}))
    db.commit()
    db.add(ChatSession(workspace_id=99, kind=kind, phase="ready", profile={}))
    with pytest.raises(Exception):
        db.commit()
    db.rollback()
