"""工作流的修改指令、版本、团队面板、选题和定位（契约第 14.2、15.3–15.5、22.1 节；核查第 5、12、21、24、29 条）。"""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy import select

from api.core.db import utcnow
from api.flow.models import Topic
from api.flow.topics import today_beijing
from api.mk import usage
from api.mk.models import Runner

from .mk_helpers import make_logged_in_account, register_merchant
from .studio_helpers import build_team, make_content, merchant, workspace_of

REVISION_KEYS = {"revision", "summary", "source", "ops", "created_at"}
ROLE_KEYS = {"key", "name", "state", "status_line", "today", "next", "blocker", "config"}
TOPIC_KEYS = {"id", "pillar", "title", "angle", "format", "planned_date", "status", "content_id", "origin"}


def _stage(workflow: dict, name: str) -> dict:
    return next(stage for stage in workflow["definition"]["stages"] if stage["type"] == name)


def _ops(client, user, *ops):
    response = client.post("/api/v1/workflow/ops", headers=user["h"], json={"ops": list(ops)})
    assert response.status_code == 200, response.text
    return response.json()


def test_workflow_missing_before_build(client, db, studio):
    user = register_merchant(client, db, "13993000001")
    missing = client.get("/api/v1/workflow", headers=user["h"])
    assert missing.status_code == 404 and missing.json()["error"]["code"] == "workflow_missing"
    team = client.get("/api/v1/team", headers=user["h"]).json()
    assert team["workflow_status"] == "none" and team["roles"] == []


def test_ops_change_per_day_and_undo(client, db, studio):
    user = merchant(client, db, "13993000002")
    out = _ops(client, user, {"op": "set", "path": "publish.per_day", "value": 2}, {"op": "set", "path": "publish.per_day", "value": 99})
    assert set(out) >= {"workflow", "revision", "rejected"}
    assert set(out["workflow"]) == {"id", "status", "revision", "definition", "updated_at"}
    assert _stage(out["workflow"], "publish")["per_day"] == 2
    assert out["workflow"]["revision"] == 2
    assert set(out["revision"]) == REVISION_KEYS and out["revision"]["source"] == "user"
    assert len(out["rejected"]) == 1 and out["rejected"][0]["op"]["value"] == 99 and out["rejected"][0]["reason"]

    nothing = _ops(client, user, {"op": "set", "path": "nope.key", "value": 1})
    assert nothing["revision"] is None and len(nothing["rejected"]) == 1

    undone = client.post("/api/v1/workflow/undo", headers=user["h"])
    assert undone.status_code == 200, undone.text
    assert _stage(undone.json()["workflow"], "publish")["per_day"] == 1
    assert undone.json()["revision"]["source"] == "undo"
    again = client.post("/api/v1/workflow/undo", headers=user["h"])
    assert again.status_code == 400 and again.json()["error"]["code"] == "nothing_to_undo"


def test_revisions_are_paged(client, db, studio):
    user = merchant(client, db, "13993000003")
    for value in (2, 3, 4):
        _ops(client, user, {"op": "set", "path": "publish.per_day", "value": value})
    first = client.get("/api/v1/workflow/revisions", headers=user["h"], params={"page": 1, "size": 2}).json()
    assert first["total"] == 4
    assert [item["revision"] for item in first["items"]] == [4, 3]
    assert set(first["items"][0]) == REVISION_KEYS
    second = client.get("/api/v1/workflow/revisions", headers=user["h"], params={"page": 2, "size": 2}).json()
    assert second["total"] == 4 and [item["revision"] for item in second["items"]] == [2, 1]
    assert client.get("/api/v1/workflow/revisions", headers=user["h"], params={"size": 500}).status_code == 422


def test_pause_and_resume(client, db, studio):
    user = merchant(client, db, "13993000004")
    assert client.post("/api/v1/workflow/pause", headers=user["h"]).json()["status"] == "paused"
    assert client.get("/api/v1/team", headers=user["h"]).json()["workflow_status"] == "paused"
    assert client.post("/api/v1/workflow/resume", headers=user["h"]).json()["status"] == "active"


def test_team_roles_follow_real_data(client, db, studio):
    user = register_merchant(client, db, "13993000005")
    build_team(client, user["h"])
    team = client.get("/api/v1/team", headers=user["h"]).json()
    assert set(team) >= {"workflow_status", "revision", "roles"}
    assert team["workflow_status"] == "active"
    roles = {role["key"]: role for role in team["roles"]}
    assert list(roles) == ["planner", "creator", "reviewer", "publisher", "engager"]
    assert all(set(role) == ROLE_KEYS for role in roles.values())

    # 策划：数的是选题，不是内容总数；下一步是最近一个还没用掉的选题
    ws = workspace_of(db, user)
    planned = db.scalars(select(Topic).where(Topic.workspace_id == ws.id, Topic.status != "skipped")).all()
    assert roles["planner"]["today"][0] == {"label": "本周选题", "value": len(planned)}
    upcoming = sorted((topic for topic in planned if topic.status == "planned"), key=lambda topic: (topic.planned_date, topic.id))
    assert roles["planner"]["next"]["label"] == f"《{upcoming[0].title}》"
    assert roles["planner"]["next"]["at"].startswith(upcoming[0].planned_date)
    # 创作：见面礼还在做
    assert roles["creator"]["state"] == "working"
    # 发布：一个能发内容的账号都没有 → 缺条件，链接用契约第 22.3 节的写法
    assert roles["publisher"]["state"] == "blocked"
    assert roles["publisher"]["blocker"]["cta_path"] == "/accounts?connect=1"
    assert roles["engager"]["state"] == "off"


def test_team_publisher_and_engager_use_usable_accounts(client, db, studio):
    user = merchant(client, db, "13993000006")
    runner, account = make_logged_in_account(client, db, user)
    content = make_content(client, db, user["h"])
    when = (utcnow() + timedelta(hours=3)).replace(microsecond=0)
    approved = client.post(f"/api/v1/contents/{content['id']}/approve", headers=user["h"], json={"scheduled_at": when.isoformat() + "Z"})
    assert approved.status_code == 200, approved.text
    _ops(client, user, {"op": "set", "path": "engage.enabled", "value": True})

    roles = {role["key"]: role for role in client.get("/api/v1/team", headers=user["h"]).json()["roles"]}
    assert roles["publisher"]["blocker"] is None and roles["publisher"]["state"] != "blocked"
    assert roles["publisher"]["next"] == {"label": content["title"], "at": when.isoformat() + "Z"}
    assert roles["engager"]["state"] == "working" and roles["engager"]["blocker"] is None

    # 执行端心跳超时算不在线（不是只看有没有被吊销）
    row = db.get(Runner, runner.runner_id)
    row.last_seen_at = utcnow() - timedelta(minutes=10)
    db.commit()
    roles = {role["key"]: role for role in client.get("/api/v1/team", headers=user["h"]).json()["roles"]}
    assert roles["engager"]["state"] == "blocked"
    assert roles["engager"]["blocker"]["cta_path"] == "/accounts?tab=runners"

    # 账号停用后不算可用的发布账号
    client.post(f"/api/v1/accounts/{account['id']}/pause", headers=user["h"])
    roles = {role["key"]: role for role in client.get("/api/v1/team", headers=user["h"]).json()["roles"]}
    assert roles["publisher"]["state"] == "blocked"


def test_removed_account_ids_are_dropped_when_reading(client, db, studio):
    user = merchant(client, db, "13993000007")
    _, account = make_logged_in_account(client, db, user)
    out = _ops(client, user, {"op": "set", "path": "publish.account_ids", "value": [account["id"]]})
    assert _stage(out["workflow"], "publish")["account_ids"] == [account["id"]]
    bad = _ops(client, user, {"op": "set", "path": "publish.account_ids", "value": [999999]})
    assert len(bad["rejected"]) == 1

    assert client.delete(f"/api/v1/accounts/{account['id']}", headers=user["h"]).status_code == 200
    workflow = client.get("/api/v1/workflow", headers=user["h"]).json()
    assert _stage(workflow, "publish")["account_ids"] == []
    # 读的时候丢掉，不改定义、不产生版本
    assert workflow["revision"] == out["workflow"]["revision"]
    state = client.get("/api/v1/assistant", headers=user["h"]).json()
    assert _stage(state["workflow"], "publish")["account_ids"] == []


def test_topics_crud_and_generate(client, db, studio):
    user = register_merchant(client, db, "13993000008")
    build_team(client, user["h"])
    ws = workspace_of(db, user)
    listed = client.get("/api/v1/topics", headers=user["h"]).json()
    assert listed and all(set(topic) == TOPIC_KEYS for topic in listed)
    today = today_beijing().isoformat()
    assert all(topic["planned_date"] >= today for topic in listed)

    created = client.post("/api/v1/topics", headers=user["h"], json={"title": "老客户回访", "planned_date": today})
    assert created.status_code == 200, created.text
    topic_id = created.json()["id"]
    assert created.json()["origin"] == "user" and created.json()["format"] == "image_text"
    assert client.post("/api/v1/topics", headers=user["h"], json={"title": "x", "planned_date": "2026-13-40"}).status_code == 400

    edited = client.put(f"/api/v1/topics/{topic_id}", headers=user["h"], json={"title": "老客户回访记", "angle": "讲一个真实的故事"})
    assert edited.status_code == 200, edited.text
    assert edited.json()["title"] == "老客户回访记" and edited.json()["angle"] == "讲一个真实的故事"
    assert client.put(f"/api/v1/topics/{topic_id}", headers=user["h"], json={"format": "gif"}).status_code == 400

    used = next(topic for topic in listed if topic["status"] == "used")
    refused = client.delete(f"/api/v1/topics/{used['id']}", headers=user["h"])
    assert refused.status_code == 409 and refused.json()["error"]["code"] == "topic_used"
    assert client.put(f"/api/v1/topics/{used['id']}", headers=user["h"], json={"title": "改"}).status_code == 409

    assert client.delete(f"/api/v1/topics/{topic_id}", headers=user["h"]).status_code == 200
    assert db.get(Topic, topic_id).status == "skipped"
    other = register_merchant(client, db, "13993000009")
    assert client.delete(f"/api/v1/topics/{topic_id}", headers=other["h"]).status_code == 404

    # 补齐：把还没用的选题都跳过，再生成一批；这一次照常计额度
    for topic in db.scalars(select(Topic).where(Topic.workspace_id == ws.id, Topic.status == "planned")).all():
        topic.status = "skipped"
    db.commit()
    before = usage.read(db, ws.id, "ai_units")
    generated = client.post("/api/v1/topics/generate", headers=user["h"])
    assert generated.status_code == 200, generated.text
    assert len(generated.json()) >= 5 and all(set(topic) == TOPIC_KEYS for topic in generated.json())
    assert usage.read(db, ws.id, "ai_units") == before + 10


def test_profile_read_update_and_new_card(client, db, studio):
    user = register_merchant(client, db, "13993000010")
    assert client.get("/api/v1/profile", headers=user["h"]).status_code == 404
    build_team(client, user["h"])
    ws = workspace_of(db, user)
    profile = client.get("/api/v1/profile", headers=user["h"]).json()
    assert set(profile) == {"brand_name", "industry", "offering", "audience", "selling_points", "tone", "goal", "platforms", "region", "card", "updated_at"}
    assert profile["industry"] and profile["card"]["tagline"]

    revision = client.get("/api/v1/workflow", headers=user["h"]).json()["revision"]
    updated = client.put("/api/v1/profile", headers=user["h"], json={"tone": "专业", "brand_name": "小码王"})
    assert updated.status_code == 200, updated.text
    assert updated.json()["tone"] == "专业" and updated.json()["brand_name"] == "小码王"
    # 改定位走 apply_ops，会生成一个版本
    assert client.get("/api/v1/workflow", headers=user["h"]).json()["revision"] == revision + 1

    before = usage.read(db, ws.id, "ai_units")
    card = client.post("/api/v1/profile/card", headers=user["h"])
    assert card.status_code == 200, card.text
    assert card.json()["card"]["tagline"]
    assert usage.read(db, ws.id, "ai_units") == before + 10


def test_normalize_keeps_plain_ops_working(client, db, studio):
    """原有指令的行为要保住（P3 会重写路径解析）。"""
    user = merchant(client, db, "13993000011")
    out = _ops(
        client,
        user,
        {"op": "add", "path": "plan.pillars", "value": "幕后花絮"},
        {"op": "remove", "path": "plan.pillars", "value": "行业知识"},
        {"op": "set", "path": "publish.slots", "value": ["21:30", "08:00"]},
        {"op": "set", "path": "review.mode", "value": "auto"},
        {"op": "set", "path": "profile.tone", "value": "轻松"},
        {"op": "add", "path": "review.mode", "value": "x"},
    )
    assert _stage(out["workflow"], "plan")["pillars"] == ["产品种草", "客户案例", "幕后花絮"]
    assert _stage(out["workflow"], "publish")["slots"] == ["08:00", "21:30"]
    assert _stage(out["workflow"], "review")["mode"] == "auto"
    assert len(out["rejected"]) == 1
    assert client.get("/api/v1/profile", headers=user["h"]).json()["tone"] == "轻松"
