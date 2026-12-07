"""访谈 → 定位卡 → 搭建团队 → 见面礼（契约第 15.2、15.3 节；核查第 4、9、12 条）。"""

from __future__ import annotations

from sqlalchemy import select

from api.content.models import ContentItem
from api.core import site
from api.core.ratelimit import limiter
from api.flow.models import ChatSession, Topic, Workflow
from api.mk import usage

from .helpers import register
from .mk_helpers import register_merchant
from .studio_helpers import INTERVIEW_ANSWERS, build_team, interview, last, names, parse_sse, run_media, say, workspace_of

STATE_KEYS = {"session_id", "phase", "messages", "profile", "workflow", "checklist", "gift"}


def test_interview_reaches_brand_card(client, db, studio):
    user = register_merchant(client, db, "13992000001")
    state = client.get("/api/v1/assistant", headers=user["h"]).json()
    assert set(state) == STATE_KEYS
    assert state["phase"] == "interview"
    assert [message["role"] for message in state["messages"]] == ["assistant"]

    first = say(client, user["h"], INTERVIEW_ANSWERS[0])
    assert "delta" in names(first) and names(first)[-1] == "done"
    assert set(last(first, "message")["message"]) >= {"id", "role", "text", "cards", "created_at"}

    events = interview(client, user["h"])
    assert "error" not in names(events)
    message = last(events, "message")["message"]
    assert [card["type"] for card in message["cards"]] == ["brand_card"]
    state = client.get("/api/v1/assistant", headers=user["h"]).json()
    assert state["phase"] == "card"
    assert set(state["profile"]["card"]) == {"tagline", "positioning", "audience_portrait", "pillars", "tone_words", "hooks"}
    # 访谈和出定位卡不计额度
    assert usage.read(db, workspace_of(db, user).id, "ai_units") == 0


def test_start_before_card_is_rejected(client, db, studio):
    user = register_merchant(client, db, "13992000002")
    client.get("/api/v1/assistant", headers=user["h"])
    response = client.post("/api/v1/assistant/start", headers=user["h"])
    assert response.status_code == 409, response.text
    assert response.json()["error"]["code"] == "profile_missing"


def test_start_builds_team_and_gift(client, db, studio):
    user = register_merchant(client, db, "13992000003")
    events = build_team(client, user["h"])
    assert "error" not in names(events), events
    steps = [(data["key"], data["state"]) for name, data in events if name == "step"]
    for key in ("profile", "workflow", "topics", "write", "images"):
        assert (key, "running") in steps and (key, "done") in steps, steps
    arrivals = [data["content"] for name, data in events if name == "content"]
    assert len(arrivals) == 3
    assert all(item["origin"] == "gift" and item["format"] == "image_text" and item["title"] for item in arrivals)

    state = last(events, "state")
    assert state["phase"] == "ready"
    assert state["gift"]["state"] == "done"
    assert state["gift"]["content_ids"] == [item["id"] for item in arrivals]
    assert state["gift"]["topic_count"] >= 5
    cards = [card["type"] for card in last(events, "message")["message"]["cards"]]
    assert cards == ["team", "gift", "checklist"]

    ws = workspace_of(db, user)
    workflow = db.scalar(select(Workflow).where(Workflow.workspace_id == ws.id))
    assert workflow is not None and workflow.gift_state == "done"
    stages = {stage["type"]: stage for stage in workflow.definition["stages"]}
    assert stages["publish"]["slots"] and stages["engage"]["keywords"]
    gift_topics = db.scalars(select(Topic).where(Topic.workspace_id == ws.id, Topic.origin == "gift")).all()
    assert len(gift_topics) == 3 and all(topic.status == "used" and topic.content_id for topic in gift_topics)
    assert client.get("/api/v1/workflow", headers=user["h"]).status_code == 200

    run_media(db)
    for item in arrivals:
        detail = client.get(f"/api/v1/contents/{item['id']}", headers=user["h"]).json()
        assert detail["status"] == "draft", detail["error"]
        assert detail["cover"] and detail["images"]
    # 见面礼（工作流建议、选题、3 条图文和配图）不计额度
    assert usage.read(db, ws.id, "ai_units") == 0


def test_start_again_returns_state_without_new_content(client, db, studio):
    user = register_merchant(client, db, "13992000004")
    build_team(client, user["h"])
    again = parse_sse(client.post("/api/v1/assistant/start", headers=user["h"]).text)
    assert names(again) == ["state", "done"]
    ws = workspace_of(db, user)
    assert len(db.scalars(select(ContentItem).where(ContentItem.workspace_id == ws.id)).all()) == 3


def test_guest_interview_then_claim(client, db, studio):
    created = client.post("/api/v1/guest/sessions")
    assert created.status_code == 200, created.text
    token = created.json()["token"]
    assert set(created.json()["state"]) == STATE_KEYS
    assert created.json()["state"]["phase"] == "interview"
    path = f"/api/v1/guest/sessions/{token}/messages"
    events = interview(client, {}, path)
    assert [card["type"] for card in last(events, "message")["message"]["cards"]] == ["brand_card"]
    restored = client.get(f"/api/v1/guest/sessions/{token}")
    assert restored.status_code == 200 and restored.json()["phase"] == "card"
    # 出了定位卡之后不再调模型，固定回复引导注册
    after = say(client, {}, "再问一句", path)
    assert "注册" in last(after, "message")["message"]["text"]

    user = register(client, phone="13992000005")
    claimed = client.post("/api/v1/assistant/claim", headers=user["h"], json={"guest_token": token})
    assert claimed.status_code == 200, claimed.text
    assert claimed.json()["claimed"] is True
    assert claimed.json()["state"]["phase"] == "card"
    assert claimed.json()["state"]["profile"]["industry"]
    # 令牌用后作废
    assert client.get(f"/api/v1/guest/sessions/{token}").status_code == 404
    assert client.post("/api/v1/assistant/claim", headers=user["h"], json={"guest_token": token}).status_code == 404
    # 认领过来的访谈可以直接搭建
    built = parse_sse(client.post("/api/v1/assistant/start", headers=user["h"]).text)
    assert "error" not in names(built) and last(built, "state")["phase"] == "ready"


def test_claim_does_not_overwrite_existing_interview(client, db, studio):
    token = client.post("/api/v1/guest/sessions").json()["token"]
    user = register(client, phone="13992000006")
    client.get("/api/v1/assistant", headers=user["h"])
    say(client, user["h"], INTERVIEW_ANSWERS[0])
    claimed = client.post("/api/v1/assistant/claim", headers=user["h"], json={"guest_token": token})
    assert claimed.status_code == 200, claimed.text
    assert claimed.json()["claimed"] is False
    assert claimed.json()["state"]["phase"] == "interview"


def test_guest_limits(client, db, studio):
    site.put(db, "assistant", {**site.get(db, "assistant"), "guest_messages_per_session": 1})
    db.commit()
    token = client.post("/api/v1/guest/sessions").json()["token"]
    path = f"/api/v1/guest/sessions/{token}/messages"
    say(client, {}, INTERVIEW_ANSWERS[0], path)
    over = client.post(path, json={"text": "第二句"})
    assert over.status_code == 400 and over.json()["error"]["code"] == "guest_limit"
    assert client.post(path, json={"text": ""}).status_code == 422
    assert client.get("/api/v1/guest/sessions/not-a-token").status_code == 404

    site.put(db, "assistant", {**site.get(db, "assistant"), "guest_sessions_per_ip_hour": 1})
    db.commit()
    limiter.clear()
    assert client.post("/api/v1/guest/sessions").status_code == 200
    assert client.post("/api/v1/guest/sessions").status_code == 429

    site.put(db, "assistant", {**site.get(db, "assistant"), "guest_enabled": False})
    db.commit()
    off = client.post("/api/v1/guest/sessions")
    assert off.status_code == 403 and off.json()["error"]["code"] == "guest_disabled"
    assert db.scalar(select(ChatSession.id).where(ChatSession.kind == "guest")) is not None
