from datetime import timedelta

from api.core.db import utcnow
from api.mk import consts
from api.mk.models import Job, PlatformAccount
from api.mk.queue import enqueue

from .mk_helpers import make_logged_in_account, register_merchant


def _progress(client, runner, job, **body):
    return client.post(f"/api/v1/runner/jobs/{job['id']}/progress", headers=runner.h, json={"lease_token": job["lease_token"], **body})


def _leased(client, db, runner, account_id, kind):
    row = db.get(PlatformAccount, account_id)
    enqueue(db, kind=kind, account=row, payload={"text": "你好"}, ref_type="test", ref_id=1)
    db.commit()
    jobs = [job for job in runner.lease() if job["kind"] == kind]
    assert jobs
    return jobs[0]


def test_reply_waiting_for_verification_shows_on_account_and_extends_lease(client, db):
    user = register_merchant(client, db, "13996200001")
    runner, account = make_logged_in_account(client, db, user)
    job = _leased(client, db, runner, account["id"], consts.KIND_REPLY_COMMENT)

    r = _progress(client, runner, job, stage="verify", reason="抖音弹出短信验证")
    assert r.status_code == 200, r.text
    current = client.get("/api/v1/accounts", headers=user["h"]).json()
    mine = next(a for a in current if a["id"] == account["id"])
    assert mine["current_job"]["verify"]["reason"] == "抖音弹出短信验证"
    notes = client.get("/api/v1/notifications", headers=user["h"])
    if notes.status_code == 200:
        body = notes.json()
        items = body.get("items", body) if isinstance(body, dict) else body
        assert any("验证" in str(n.get("title", "")) for n in items)

    # 心跳续租：等验证的任务可以续到比平时更久
    db.expire_all()
    row = db.get(Job, job["id"])
    row.leased_at = utcnow() - timedelta(seconds=row.lease_seconds * 2)
    row.lease_expires_at = utcnow() + timedelta(seconds=5)
    db.commit()
    runner.heartbeat(running=[job["id"]])
    db.expire_all()
    assert db.get(Job, job["id"]).lease_expires_at > utcnow() + timedelta(seconds=30)

    assert _progress(client, runner, job, stage="verified").status_code == 200
    current = client.get("/api/v1/accounts", headers=user["h"]).json()
    mine = next(a for a in current if a["id"] == account["id"])
    assert "verify" not in (mine["current_job"] or {})


def test_read_jobs_can_wait_for_verification_but_login_cannot(client, db):
    user = register_merchant(client, db, "13996200002")
    runner, account = make_logged_in_account(client, db, user)
    job = _leased(client, db, runner, account["id"], consts.KIND_FETCH_COMMENTS)
    assert _progress(client, runner, job, stage="verify", reason="出现验证码").status_code == 200
    mine = next(a for a in client.get("/api/v1/accounts", headers=user["h"]).json() if a["id"] == account["id"])
    assert mine["current_job"]["verify"]["doing"] == "读评论"
    assert runner.report(job, result={"comments": []}).status_code == 200

    login = client.post(f"/api/v1/accounts/{account['id']}/login", headers=user["h"], json={"timeout_s": 120})
    assert login.status_code == 200, login.text
    leased = [j for j in runner.lease() if j["kind"] == consts.KIND_LOGIN]
    assert leased
    assert _progress(client, runner, leased[0], stage="verify", reason="x").status_code == 409
