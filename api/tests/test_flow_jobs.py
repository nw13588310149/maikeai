"""调度任务 flow_plan、flow_produce、flow_report、flow_cleanup（契约第 19 节；核查第 14 条）。"""

from __future__ import annotations

from datetime import datetime, time, timedelta

from sqlalchemy import select

from api.content.models import ContentItem, RenderJob
from api.core.db import utcnow
from api.flow.jobs import flow_cleanup, flow_plan, flow_produce, flow_report
from api.flow.models import ChatSession, Topic
from api.flow.topics import today_beijing
from api.mk import usage
from api.models import Message, WorkspaceSubscription

from .mk_helpers import register_merchant
from .studio_helpers import build_team, merchant, run_media, workspace_of


def _built(client, db, phone: str):
    user = register_merchant(client, db, phone)
    build_team(client, user["h"])
    return user, workspace_of(db, user)


def _topics(db, ws_id: int) -> list[Topic]:
    db.expire_all()
    return list(db.scalars(select(Topic).where(Topic.workspace_id == ws_id).order_by(Topic.id)).all())


def test_worker_registers_flow_jobs():
    from api.worker import JOBS

    expected = {
        "flow_plan": 600,
        "flow_produce": 60,
        "flow_publish": 20,
        "flow_report": 600,
        "flow_cleanup": 3600,
        "media_cleanup": 3600,
    }
    actual = {name: JOBS[name][0] for name in expected}
    assert actual == expected


def test_flow_plan_fills_the_week_once(client, db, studio):
    user, ws = _built(client, db, "13990100001")
    before_units = usage.read(db, ws.id, "ai_units")
    # 搭建时排的一周选题里 3 个做成了见面礼：已经用掉的也算这一周的量，不再补
    assert len(_topics(db, ws.id)) == 5
    assert flow_plan(db) == 0
    assert len(_topics(db, ws.id)) == 5 and usage.read(db, ws.id, "ai_units") == before_units

    ops = client.post("/api/v1/workflow/ops", headers=user["h"], json={"ops": [{"op": "set", "path": "plan.topics_per_week", "value": 7}]})
    assert ops.status_code == 200, ops.text
    assert flow_plan(db) == 2
    topics = _topics(db, ws.id)
    assert len(topics) == 7 and len({topic.title for topic in topics}) == 7
    assert usage.read(db, ws.id, "ai_units") == before_units + 10
    assert flow_plan(db) == 0

    # 暂停的、订阅到期的不排
    for topic in topics:
        if topic.status == "planned":
            topic.status = "skipped"
    db.commit()
    client.post("/api/v1/workflow/pause", headers=user["h"])
    assert flow_plan(db) == 0
    client.post("/api/v1/workflow/resume", headers=user["h"])
    sub = db.scalar(select(WorkspaceSubscription).where(WorkspaceSubscription.workspace_id == ws.id))
    sub.expire_at = utcnow() - timedelta(seconds=1)
    db.commit()
    assert flow_plan(db) == 0
    sub.expire_at = utcnow() + timedelta(days=5)
    db.commit()
    assert flow_plan(db) == 4


def test_flow_plan_skips_workspace_without_profile_or_quota(client, db, studio):
    # 有工作流但没有定位（不该出现，出现了也不能让整个任务报错）
    merchant(client, db, "13990100002")
    user, ws = _built(client, db, "13990100003")
    for topic in _topics(db, ws.id):
        topic.status = "skipped"
    sub = db.scalar(select(WorkspaceSubscription).where(WorkspaceSubscription.workspace_id == ws.id))
    usage.bump(db, ws.id, "ai_units", sub.ai_units)
    db.commit()
    assert flow_plan(db) == 0
    usage.bump(db, ws.id, "ai_units", -sub.ai_units)
    db.commit()
    assert flow_plan(db) == 5


def test_flow_produce_starts_due_topics(client, db, studio):
    user, ws = _built(client, db, "13990100004")
    today = today_beijing().isoformat()
    # 见面礼的 3 条还在做：同时在做的不超过 3 条
    planned = [topic for topic in _topics(db, ws.id) if topic.status == "planned"]
    planned[0].planned_date = today
    db.commit()
    assert flow_produce(db) == 0
    run_media(db)

    assert flow_produce(db) == 1
    topic = db.get(Topic, planned[0].id)
    db.refresh(topic)
    assert topic.status == "used" and topic.content_id
    item = db.get(ContentItem, topic.content_id)
    assert item.origin == "plan" and item.status == "generating" and item.topic_id == topic.id and item.brief["topic"] == topic.title
    assert db.scalar(select(RenderJob).where(RenderJob.content_id == item.id)).status == "queued"
    # 后天之后的不提前做
    assert flow_produce(db) == 0

    # 每次最多 2 条，加上正在做的那条刚好 3 条，再多的留到下次
    for index in range(4):
        db.add(Topic(workspace_id=ws.id, title=f"到期的选题 {index}", planned_date=today, format="image_text", origin="user"))
    db.commit()
    assert flow_produce(db) == 2
    assert flow_produce(db) == 0
    run_media(db)
    assert flow_produce(db) == 2
    client.post("/api/v1/workflow/pause", headers=user["h"])
    db.add(Topic(workspace_id=ws.id, title="暂停时到期的", planned_date=today, format="image_text", origin="user"))
    db.commit()
    run_media(db)
    assert flow_produce(db) == 0


def test_flow_report_once_a_day_after_nine(client, db, studio):
    user, ws = _built(client, db, "13990100005")
    _built(client, db, "13990100006")
    day = today_beijing()
    usage.bump(db, ws.id, "produced", 2)
    usage.bump(db, ws.id, "published", 1)
    db.commit()
    morning = datetime.combine(day, time(2, 0))      # 北京时间 10:00
    evening = datetime.combine(day, time(13, 30))    # 北京时间 21:30
    assert flow_report(db, now=morning) == 0
    assert flow_report(db, now=evening) == 1
    message = db.scalar(select(Message).where(Message.title == "今天的战报"))
    assert message.user_id == user["user"]["id"] and message.link == f"/team?view=report&day={day.isoformat()}"
    assert "做好 2 条内容" in message.body and "发出 1 条" in message.body
    assert flow_report(db, now=evening) == 0
    assert len(db.scalars(select(Message).where(Message.title == "今天的战报")).all()) == 1


def test_flow_cleanup_removes_stale_guest_sessions(client, db, studio):
    old = client.post("/api/v1/guest/sessions").json()["token"]
    fresh = client.post("/api/v1/guest/sessions").json()["token"]
    sessions = db.scalars(select(ChatSession).where(ChatSession.kind == "guest").order_by(ChatSession.id)).all()
    sessions[0].updated_at = utcnow() - timedelta(days=8)
    db.commit()
    assert flow_cleanup(db) == 1
    assert client.get(f"/api/v1/guest/sessions/{old}").status_code == 404
    assert client.get(f"/api/v1/guest/sessions/{fresh}").status_code == 200
