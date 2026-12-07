"""策划参考同类热门笔记：参考词、参考账号的设置，每天读一遍，读回来的交给选题。"""

from __future__ import annotations

from sqlalchemy import select

from api.flow.jobs import flow_refs
from api.ai.assistant import _parse_topics
from api.ai.prompts_studio import topics_messages
from api.ai.types import Usage
from api.flow import topics as topics_module
from api.flow.models import Topic, Workflow
from api.flow.references import collect
from api.flow.topics import generate_and_store
from api.mk import consts
from api.mk.models import Item, Job

from .mk_helpers import make_logged_in_account, register_merchant
from .studio_helpers import build_team, full_day, workspace_of


def _ops(client, user, *ops):
    return client.post("/api/v1/workflow/ops", headers=user["h"], json={"ops": list(ops)})


def _plan(client, user) -> dict:
    workflow = client.get("/api/v1/workflow", headers=user["h"]).json()
    return next(stage for stage in workflow["definition"]["stages"] if stage["type"] == "plan")


def test_ref_settings_are_validated(client, db, studio):
    user = register_merchant(client, db, "13990200001")
    build_team(client, user["h"])
    assert _plan(client, user)["ref_keywords"] == [] and _plan(client, user)["ref_accounts"] == []
    assert _ops(client, user, {"op": "set", "path": "plan.ref_keywords", "value": ["水世界攻略"]}).status_code == 200
    assert _ops(client, user, {"op": "add", "path": "plan.ref_keywords", "value": "水世界新手"}).status_code == 200
    accounts = [{"url": "https://www.xiaohongshu.com/user/profile/abc", "name": "同类博主"}]
    assert _ops(client, user, {"op": "set", "path": "plan.ref_accounts", "value": accounts}).status_code == 200
    plan = _plan(client, user)
    assert plan["ref_keywords"] == ["水世界攻略", "水世界新手"]
    assert plan["ref_accounts"] == [{"platform": "xhs", "url": accounts[0]["url"], "name": "同类博主"}]
    assert len(_ops(client, user, {"op": "set", "path": "plan.ref_accounts", "value": [{"url": "https://example.com/a"}]}).json()["rejected"]) == 1
    assert len(_ops(client, user, {"op": "set", "path": "plan.ref_keywords", "value": ["x" * 31]}).json()["rejected"]) == 1


def test_refs_are_read_daily_and_feed_topics(client, db, studio, monkeypatch):
    user = register_merchant(client, db, "13990200002")
    full_day(client, user["h"])
    build_team(client, user["h"])
    runner, account = make_logged_in_account(client, db, user)
    ws = workspace_of(db, user)
    assert flow_refs(db) == 0
    assert _ops(client, user, {"op": "set", "path": "plan.ref_keywords", "value": ["水世界攻略"]}).status_code == 200
    assert flow_refs(db) == 1
    assert flow_refs(db) == 0
    job = runner.lease()[0]
    assert job["kind"] == consts.KIND_SEARCH and job["payload"]["keyword"] == "水世界攻略"
    items = [
        {"platform_item_id": "n1", "url": "https://fake/n1", "title": "新手前三天怎么分配资源", "content": "先升仓库", "author_uid": "other", "author_name": "甲", "like_count": 50},
        {"platform_item_id": "n2", "url": "https://fake/n2", "title": "硅矿别乱用", "content": "", "author_uid": "other", "author_name": "乙", "like_count": 900},
        {"platform_item_id": "n3", "url": "https://fake/n3", "title": "我自己的笔记", "content": "", "author_uid": f"fake-uid-{account['id']}", "author_name": "我", "like_count": 9999},
    ]
    assert runner.report(job, result={"items": items}).status_code == 200
    db.expire_all()
    assert db.scalar(select(Item).where(Item.platform_item_id == "n1")) is None
    assert db.get(Job, job["id"]).status == consts.JOB_DONE
    refs = collect(db, ws.id)
    assert [ref["title"] for ref in refs] == ["硅矿别乱用", "新手前三天怎么分配资源"]

    seen: dict = {}

    def fake_plan(cfg, brief, card, *, references=(), n=1, **kwargs):
        seen["references"] = list(references)
        return [{"pillar": kwargs["pillars"][0], "title": "硅矿该先给谁", "angle": "讲三个优先级", "format": "image_text", "ref": 0}], Usage()

    monkeypatch.setattr(topics_module, "plan_topics", fake_plan)
    workflow = db.scalar(select(Workflow).where(Workflow.workspace_id == ws.id))
    definition = dict(workflow.definition)
    db.query(Topic).filter(Topic.workspace_id == ws.id).delete()
    db.commit()
    rows = generate_and_store(db, ws, n=1, charge_units=False)
    assert seen["references"][0]["title"] == "硅矿别乱用"
    assert rows[-1].angle == "讲三个优先级 参考：《硅矿别乱用》"
    db.commit()
    assert [ref["title"] for ref in collect(db, ws.id)] == ["新手前三天怎么分配资源"]
    assert workflow.definition == definition


def test_topic_ref_index_is_checked_and_prompted():
    raw = {"topics": [{"pillar": "a", "title": "一", "angle": "", "format": "image_text", "ref": 1}, {"pillar": "a", "title": "二", "format": "image_text", "ref": 5}, {"pillar": "a", "title": "三", "ref": True}]}
    parsed = _parse_topics(["a"], ["image_text"], 3, [], 2, raw)
    assert [item.get("ref") for item in parsed] == [1, None, None]
    _, user_text = topics_messages(None, {}, ["a"], ["image_text"], 3, [], "", [{"title": "硅矿别乱用", "likes": 900}])
    assert "硅矿别乱用" in user_text
