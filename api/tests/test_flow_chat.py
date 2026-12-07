"""日常对话：边生成边送、每轮计额度、修改和内容卡片、对话锁（契约第 13.4、15.1、15.3 节；核查第 25、34 条）。"""

from __future__ import annotations

import threading
from datetime import timedelta

import pytest
from sqlalchemy import select

from api.ai import AssistantResult, Usage
from api.content.models import ContentItem
from api.core.db import utcnow
from api.core.errors import AppError
from api.flow.chat import turn_stream
from api.flow.models import ChatMessage, Workflow
from api.flow.sessions import main_session, session_lock
from api.flow.sse import stream_call
from api.mk import usage
from api.models import CronLock, WorkspaceSubscription

from .mk_helpers import register_merchant
from .studio_helpers import build_team, last, names, parse_sse, say, workspace_of


def _ready(client, db, phone: str):
    user = register_merchant(client, db, phone)
    build_team(client, user["h"])
    return user, workspace_of(db, user)


def test_stream_call_hands_out_deltas_before_the_call_returns():
    got_first = threading.Event()

    def call(on_delta):
        on_delta("一")
        # 整轮结束后才补发的话，这里永远等不到
        assert got_first.wait(5)
        on_delta("二")
        return "完"

    out = []
    for kind, value in stream_call(call):
        out.append((kind, value))
        got_first.set()
    assert out == [("delta", "一"), ("delta", "二"), ("result", "完")]

    def broken(on_delta):
        on_delta("半句")
        raise RuntimeError("上游断了")

    with pytest.raises(RuntimeError):
        list(stream_call(broken))


def test_chat_reply_is_streamed_while_the_model_is_still_writing(client, db, studio, monkeypatch):
    user, ws = _ready(client, db, "13999000001")
    session = main_session(db, ws.id)
    delivered = threading.Event()

    def slow_turn(cfg, brief, *, definition, context, history, text, on_delta=None):
        on_delta("第一段")
        assert delivered.wait(10), "第一段还没送出去，模型这边就已经写完了"
        on_delta("第二段")
        return AssistantResult(reply="第一段第二段", ops=(), actions=(), usage=Usage(units=1, calls=1, tokens_in=7, tokens_out=9), model="test")

    monkeypatch.setattr("api.flow.chat.assistant_turn", slow_turn)
    events = []
    for chunk in turn_stream(db, session.id, "在吗", workspace=ws, user_id=user["user"]["id"]):
        events.extend(parse_sse(chunk))
        if events[-1][0] == "delta":
            delivered.set()
    assert [data["text"] for name, data in events if name == "delta"] == ["第一段", "第二段"]
    assert names(events)[-2:] == ["state", "message"]
    assert last(events, "message")["message"]["text"] == "第一段第二段"
    stored = db.scalars(select(ChatMessage).where(ChatMessage.session_id == session.id).order_by(ChatMessage.id.desc()).limit(2)).all()
    assert [row.role for row in stored] == ["assistant", "user"]
    assert stored[0].usage == {"model": "test", "units": 1, "tokens_in": 7, "tokens_out": 9}


def test_each_chat_turn_costs_one_unit_and_applies_changes(client, db, studio):
    user, ws = _ready(client, db, "13999000002")
    before = usage.read(db, ws.id, "ai_units")
    events = say(client, user["h"], "以后每天发 2 条")
    assert "error" not in names(events) and "delta" in names(events) and names(events)[-1] == "done"
    assert usage.read(db, ws.id, "ai_units") == before + 1
    message = last(events, "message")["message"]
    cards = [card for card in message["cards"] if card["type"] == "change"]
    assert len(cards) == 1 and cards[0]["rejected"] == [] and cards[0]["summary"]
    workflow = client.get("/api/v1/workflow", headers=user["h"]).json()
    assert cards[0]["revision"] == workflow["revision"]
    assert next(stage for stage in workflow["definition"]["stages"] if stage["type"] == "publish")["per_day"] == 2
    # 流里的 state 带着改完之后的工作流
    assert last(events, "state")["workflow"]["revision"] == workflow["revision"]

    # 超出范围的修改被拒绝：不生成版本，原因写在卡片里
    rejected = say(client, user["h"], "以后每天发 9 条")
    card = next(card for card in last(rejected, "message")["message"]["cards"] if card["type"] == "change")
    assert card["revision"] is None and len(card["rejected"]) == 1
    assert client.get("/api/v1/workflow", headers=user["h"]).json()["revision"] == workflow["revision"]
    assert usage.read(db, ws.id, "ai_units") == before + 2


def test_create_content_from_chat_carries_a_content_card(client, db, studio):
    user, ws = _ready(client, db, "13999000003")
    events = say(client, user["h"], "帮我写一条关于新店开业的图文")
    assert "error" not in names(events)
    arrived = last(events, "content")["content"]
    assert arrived["origin"] == "chat" and arrived["status"] == "generating" and arrived["format"] == "image_text"
    cards = last(events, "message")["message"]["cards"]
    assert {"type": "content", "content_id": arrived["id"]} in cards
    row = db.get(ContentItem, arrived["id"])
    assert row.workspace_id == ws.id and "新店开业" in row.brief["topic"]
    # 卡片落了库，刷新页面还在
    state = client.get("/api/v1/assistant", headers=user["h"]).json()
    assert {"type": "content", "content_id": arrived["id"]} in state["messages"][-1]["cards"]


def test_pause_and_resume_from_chat(client, db, studio):
    user, ws = _ready(client, db, "13999000004")
    say(client, user["h"], "先暂停一下")
    db.expire_all()
    assert db.scalar(select(Workflow.status).where(Workflow.workspace_id == ws.id)) == "paused"
    say(client, user["h"], "恢复吧")
    db.expire_all()
    assert db.scalar(select(Workflow.status).where(Workflow.workspace_id == ws.id)) == "active"


def test_chat_stops_before_the_model_when_quota_or_subscription_is_gone(client, db, studio, monkeypatch):
    user, ws = _ready(client, db, "13999000005")
    session = main_session(db, ws.id)
    sub = db.scalar(select(WorkspaceSubscription).where(WorkspaceSubscription.workspace_id == ws.id))
    usage.bump(db, ws.id, "ai_units", sub.ai_units - usage.read(db, ws.id, "ai_units"))
    db.commit()

    def never(*_args, **_kwargs):
        raise AssertionError("额度不够时不应该调模型")

    monkeypatch.setattr("api.flow.chat.assistant_turn", never)
    count = len(db.scalars(select(ChatMessage.id).where(ChatMessage.session_id == session.id)).all())
    events = say(client, user["h"], "以后每天发 2 条")
    assert names(events) == ["error", "done"]
    assert last(events, "error")["code"] == "ai_quota_exceeded" and last(events, "error")["message"]
    assert len(db.scalars(select(ChatMessage.id).where(ChatMessage.session_id == session.id)).all()) == count
    assert usage.read(db, ws.id, "ai_units") == sub.ai_units

    sub.expire_at = utcnow() - timedelta(seconds=1)
    db.commit()
    expired = say(client, user["h"], "在吗")
    assert last(expired, "error")["code"] == "subscription_required"


def test_session_lock_lives_in_the_database(client, db):
    with session_lock(77):
        # 锁是库里的一行：另一个进程、另一台机器看到的是同一把
        row = db.scalar(select(CronLock).where(CronLock.name == "chat:77"))
        assert row is not None and row.expires_at > utcnow()
        with pytest.raises(AppError) as caught:
            with session_lock(77, wait=0.3):
                pass
        assert caught.value.code == "session_busy" and caught.value.status == 409
        # 别的对话不受影响
        with session_lock(78, wait=0.3):
            pass
    db.expire_all()
    assert db.scalar(select(CronLock).where(CronLock.name == "chat:77")) is None
    with session_lock(77, wait=0.3):
        pass

    # 占着锁的进程崩了：到期之后别人可以接手
    with session_lock(79, ttl=-1):
        with session_lock(79, wait=0.3):
            pass


def test_second_message_waits_for_the_first_then_gives_up(client, db, studio, monkeypatch):
    user, ws = _ready(client, db, "13999000006")
    session = main_session(db, ws.id)
    monkeypatch.setattr("api.flow.sessions.LOCK_WAIT_SECONDS", 0.3)
    with session_lock(session.id):
        response = client.post("/api/v1/assistant/messages", headers=user["h"], json={"text": "在吗"})
    events = parse_sse(response.text)
    assert names(events) == ["error", "done"] and last(events, "error")["code"] == "session_busy"
