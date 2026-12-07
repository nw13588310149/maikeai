from __future__ import annotations

from sqlalchemy import select

from api.core.db import utcnow
from api.mk import consts
from api.mk.browse import job_mk_routine
from api.mk.models import Job, PlatformAccount
from api.models import Workspace

from .mk_helpers import make_logged_in_account, register_merchant

ALL_DAY = [{"start": "00:00", "end": "23:59"}]


def _grant_browse(client, user, account_id: int, **extra) -> None:
    grants = {"browse": {"enabled": True}, **extra}
    r = client.put(f"/api/v1/accounts/{account_id}/grants", headers=user["h"], json={"grants": grants, "risk_ack": True})
    assert r.status_code == 200, r.text


def test_routine_needs_browse_grant(client, db):
    user = register_merchant(client, db, "13996000001")
    _, account = make_logged_in_account(client, db, user)
    r = client.put(f"/api/v1/accounts/{account['id']}/routine", headers=user["h"], json={"enabled": True, "windows": ALL_DAY})
    assert r.status_code == 400 and r.json()["error"]["code"] == "grant_required"


def test_routine_validation(client, db):
    user = register_merchant(client, db, "13996000002")
    _, account = make_logged_in_account(client, db, user)
    _grant_browse(client, user, account["id"])
    workspace = db.get(Workspace, db.get(PlatformAccount, account["id"]).workspace_id)
    workspace.settings = {**workspace.settings, "active_start": "09:00", "active_end": "22:00"}
    db.commit()
    url = f"/api/v1/accounts/{account['id']}/routine"
    for body in (
        {"topics": ["话题"] * 11},
        {"topics": ["这" * 21]},
        {"windows": []},
        {"windows": [{"start": "08:00", "end": "10:00"}]},
        {"windows": [{"start": "12:00", "end": "11:00"}]},
        {"windows": [{"start": "9:00", "end": "11:00"}]},
        {"session_minutes": 4},
        {"session_minutes": 31},
        {"sessions_per_day": 5},
    ):
        r = client.put(url, headers=user["h"], json=body)
        assert r.status_code == 400 and r.json()["error"]["code"] == "bad_params", body
    r = client.put(url, headers=user["h"], json={"enabled": True, "topics": [" 烘焙 ", "烘焙", "早餐"], "windows": [{"start": "19:00", "end": "21:00"}], "session_minutes": 10, "sessions_per_day": 1})
    assert r.status_code == 200, r.text
    assert r.json()["routine"] == {"enabled": True, "topics": ["烘焙", "早餐"], "windows": [{"start": "19:00", "end": "21:00"}], "session_minutes": 10, "sessions_per_day": 1}
    # 关掉浏览授权，日常互动跟着停
    client.put(f"/api/v1/accounts/{account['id']}/grants", headers=user["h"], json={"grants": {"browse": {"enabled": False}}})
    assert client.get(f"/api/v1/accounts/{account['id']}", headers=user["h"]).json()["routine"]["enabled"] is False


def test_scheduler_enqueues_browse_inside_window(client, db):
    user = register_merchant(client, db, "13996000003")
    runner, account = make_logged_in_account(client, db, user)
    _grant_browse(client, user, account["id"], like={"enabled": True})
    r = client.put(f"/api/v1/accounts/{account['id']}/routine", headers=user["h"], json={"enabled": True, "topics": ["烘焙"], "windows": ALL_DAY, "session_minutes": 10, "sessions_per_day": 2})
    assert r.status_code == 200, r.text
    assert job_mk_routine(db, now=utcnow()) == 1
    # 一小时内不会再开第二次
    assert job_mk_routine(db, now=utcnow()) == 0
    job = db.scalar(select(Job).where(Job.kind == consts.KIND_BROWSE))
    assert job.payload["topics"] == ["烘焙"]
    assert 0 < job.payload["minutes"] <= 10
    assert job.payload["budget"]["like"] > 0 and job.payload["budget"]["comment"] == 0
    assert job.lease_seconds == job.payload["minutes"] * 60 + 120
    leased = runner.lease()[0]
    assert leased["kind"] == "browse"


def test_scheduler_skips_when_paused_and_risk_stops_routine(client, db):
    user = register_merchant(client, db, "13996000004")
    runner, account = make_logged_in_account(client, db, user)
    _grant_browse(client, user, account["id"])
    client.put(f"/api/v1/accounts/{account['id']}/routine", headers=user["h"], json={"enabled": True, "windows": ALL_DAY})
    client.post("/api/v1/automation/pause", headers=user["h"])
    db.expire_all()
    assert job_mk_routine(db, now=utcnow()) == 0
    client.post("/api/v1/automation/resume", headers=user["h"])
    db.expire_all()
    assert job_mk_routine(db, now=utcnow()) == 1
    job = runner.lease()[0]
    r = runner.report(job, status="failed", result={"minutes": 1, "viewed": 3, "liked": 0, "favorited": 0, "followed": 0, "commented": 0, "summary": "看了 3 条", "actions": []}, error_code="captcha", error="出现验证码")
    assert r.status_code == 200, r.text
    db.expire_all()
    row = db.get(PlatformAccount, account["id"])
    assert row.state == consts.ACCOUNT_RISK_PAUSED
    assert row.routine["enabled"] is False
