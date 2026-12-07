from __future__ import annotations

from datetime import timedelta

from sqlalchemy import select

from api.core.db import utcnow
from api.mk import consts
from api.mk import usage as counters
from api.mk.browse import job_mk_routine
from api.mk.jobs import cleanup
from api.mk.models import Activity, BrowseSession, OutreachAction, PlatformAccount

import pytest

from .mk_helpers import make_logged_in_account, register_merchant


@pytest.fixture(autouse=True)
def _fake_llm(monkeypatch):
    monkeypatch.setenv("LLM_FAKE", "1")

ITEMS = [
    {"ref": "1", "title": "社区烘焙店的早餐套餐", "author": "小王", "summary": "烘焙早餐怎么定价", "kind": "post", "url": "https://fake/post/a"},
    {"ref": "2", "title": "今天的猫", "author": "小李", "summary": "猫", "kind": "post", "url": "https://fake/post/b"},
    {"ref": "3", "title": "烘焙新手入门", "author": "小张", "summary": "烘焙", "kind": "video", "url": "https://fake/post/c"},
]


def _browse_job(client, db, user, phone_grants: dict):
    runner, account = make_logged_in_account(client, db, user)
    grants = {"browse": {"enabled": True}, **phone_grants}
    assert client.put(f"/api/v1/accounts/{account['id']}/grants", headers=user["h"], json={"grants": grants, "risk_ack": True}).status_code == 200
    r = client.put(f"/api/v1/accounts/{account['id']}/routine", headers=user["h"], json={"enabled": True, "topics": ["烘焙"], "windows": [{"start": "00:00", "end": "23:59"}]})
    assert r.status_code == 200, r.text
    assert job_mk_routine(db, now=utcnow()) == 1
    return runner, account, runner.lease()[0]


def _judge(client, runner, job, items=ITEMS, token=None):
    return client.post(f"/api/v1/runner/jobs/{job['id']}/judge", headers=runner.h, json={"lease_token": token or job["lease_token"], "items": items})


def test_judge_trims_by_grants_and_drafts_review_comments(client, db):
    user = register_merchant(client, db, "13997000001")
    runner, account, job = _browse_job(client, db, user, {"like": {"enabled": True}, "comment": {"enabled": True}})
    workspace_id = db.get(PlatformAccount, account["id"]).workspace_id
    before = counters.read(db, workspace_id, "ai_units")
    r = _judge(client, runner, job)
    assert r.status_code == 200, r.text
    actions = r.json()["actions"]
    assert {entry["action"] for entry in actions} == {"like"}
    assert {entry["ref"] for entry in actions} == {"1", "3"}
    db.expire_all()
    assert counters.read(db, workspace_id, "ai_units") == before + 1
    draft = db.scalar(select(OutreachAction).where(OutreachAction.account_id == account["id"]))
    assert draft.state == consts.ACTION_DRAFT and draft.lead_id is None and draft.kind == "comment"
    assert draft.target["url"] == "https://fake/post/a" and draft.target["reason"]
    pending = db.scalar(select(Activity).where(Activity.state == "pending_review"))
    assert pending.text == draft.text and pending.target["title"] == ITEMS[0]["title"]
    listed = client.get("/api/v1/actions", headers=user["h"], params={"state": "draft"})
    if listed.status_code == 200:
        body = listed.json()
        rows = body["items"] if isinstance(body, dict) else body
        assert any(row["id"] == draft.id and row["target"]["url"] for row in rows)
    # 选了不发，留痕一并去掉
    assert client.post("/api/v1/actions/batch", headers=user["h"], json={"ids": [draft.id], "op": "reject"}).status_code == 200
    db.expire_all()
    assert db.scalar(select(Activity).where(Activity.state == "pending_review")) is None


def test_judge_limits_and_lease(client, db):
    user = register_merchant(client, db, "13997000002")
    runner, _, job = _browse_job(client, db, user, {"like": {"enabled": True}})
    assert _judge(client, runner, job, token="wrong").status_code == 409
    for _ in range(consts.JUDGE_CALLS):
        assert _judge(client, runner, job).status_code == 200
    r = _judge(client, runner, job)
    assert r.status_code == 409 and r.json()["error"]["code"] == "judge_limit"


def test_browse_result_records_session_and_activities(client, db):
    user = register_merchant(client, db, "13997000003")
    runner, account, job = _browse_job(client, db, user, {"like": {"enabled": True}})
    shot = runner.upload_jpeg(job)
    assert shot.status_code == 200, shot.text
    result = {
        "minutes": 6, "viewed": 18, "liked": 1, "favorited": 0, "followed": 0, "commented": 0,
        "summary": "按「烘焙」看了 18 条内容，点赞 1",
        "actions": [
            {"action": "like", "state": "done", "reason": "讲烘焙早餐", "artifact_id": shot.json()["artifact_id"],
             "target": {"kind": "post", "title": "社区烘焙店的早餐套餐", "author": "小王", "url": "https://fake/post/a"}},
        ],
    }
    assert runner.report(job, result=result).status_code == 200
    sessions = client.get("/api/v1/activities/sessions", headers=user["h"], params={"account_id": account["id"]}).json()
    assert len(sessions) == 1 and sessions[0]["minutes"] == 6 and sessions[0]["viewed"] == 18 and sessions[0]["summary"].startswith("按")
    page = client.get("/api/v1/activities", headers=user["h"], params={"account_id": account["id"], "action": "like"}).json()
    assert page["total"] == 1
    item = page["items"][0]
    assert item["state"] == "done" and item["session_id"] == sessions[0]["id"] and item["artifact_id"] == shot.json()["artifact_id"]
    today = client.get("/api/v1/automation", headers=user["h"]).json()["today"]
    assert today["like"] == 1 and today["browse"] == 6
    day = counters.day_period()
    assert client.get("/api/v1/activities", headers=user["h"], params={"day": day}).json()["total"] == 1
    assert client.get("/api/v1/activities", headers=user["h"], params={"day": "2020-01-01"}).json()["total"] == 0


def test_failed_browse_still_records_done_part(client, db):
    user = register_merchant(client, db, "13997000004")
    runner, account, job = _browse_job(client, db, user, {"like": {"enabled": True}})
    result = {
        "minutes": 2, "viewed": 5, "liked": 1, "favorited": 0, "followed": 0, "commented": 0, "summary": "看了 5 条",
        "actions": [{"action": "like", "state": "uncertain", "reason": "相关", "target": {"kind": "post", "title": "t", "author": "a", "url": "https://fake/post/x"}}],
    }
    assert runner.report(job, status="failed", result=result, error_code="rate_limited", error="操作频繁").status_code == 200
    db.expire_all()
    assert db.scalar(select(BrowseSession).where(BrowseSession.account_id == account["id"])).viewed == 5
    assert db.scalar(select(Activity).where(Activity.account_id == account["id"])).state == "uncertain"


def test_cleanup_drops_old_activities(client, db):
    user = register_merchant(client, db, "13997000005")
    _, account = make_logged_in_account(client, db, user)
    row = db.get(PlatformAccount, account["id"])
    old = utcnow() - timedelta(days=consts.ACTIVITY_KEEP_DAYS + 1)
    db.add(Activity(workspace_id=row.workspace_id, account_id=row.id, platform="fake", action="like", state="done", created_at=old))
    db.add(Activity(workspace_id=row.workspace_id, account_id=row.id, platform="fake", action="like", state="done"))
    db.add(BrowseSession(workspace_id=row.workspace_id, account_id=row.id, platform="fake", started_at=old))
    db.commit()
    cleanup(db)
    assert len(db.scalars(select(Activity)).all()) == 1
    assert db.scalars(select(BrowseSession)).all() == []
