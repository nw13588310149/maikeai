from __future__ import annotations

from datetime import timedelta

from sqlalchemy import select

from api.core.db import utcnow
from api.mk import consts
from api.mk.jobs import job_mk_leases
from api.mk.models import Job, OutreachAction, PlatformAccount, Runner
from api.mk.queue import enqueue
from api.models import Workspace, WorkspaceSubscription

from .mk_helpers import FakeRunner, make_logged_in_account, register_merchant


def test_pair_code_invalid_and_success(client, db):
    user = register_merchant(client, db, "13991000001")
    bad = client.post("/api/v1/runner/pair", json={"code": "BAD-CODE", "name": "x"})
    assert bad.status_code == 400
    assert bad.json()["error"]["code"] == "pair_code_invalid"
    runner = FakeRunner(client, user["h"])
    data = runner.pair()
    assert data["token"]
    again = client.post("/api/v1/runner/pair", json={"code": "BAD-CODE", "name": "x"})
    assert again.status_code == 400


def test_runner_token_revoke(client, db):
    user = register_merchant(client, db, "13991000002")
    runner = FakeRunner(client, user["h"])
    runner.pair()
    assert runner.heartbeat()["ok"] is True
    delete = client.delete(f"/api/v1/runners/{runner.runner_id}", headers=user["h"])
    assert delete.status_code == 200
    r = client.post("/api/v1/runner/heartbeat", headers=runner.h, json={"running": [], "open_accounts": []})
    assert r.status_code == 401


def test_account_create_risk_ack_no_seat_limit_and_subscription(client, db):
    user = register_merchant(client, db, "13991000003")
    runner = FakeRunner(client, user["h"])
    runner.pair()
    no_ack = client.post(
        "/api/v1/accounts",
        headers=user["h"],
        json={"platform": "fake", "runtime": "local", "runner_id": runner.runner_id},
    )
    assert no_ack.status_code == 409
    one = client.post(
        "/api/v1/accounts",
        headers=user["h"],
        json={"platform": "fake", "runtime": "local", "runner_id": runner.runner_id, "risk_ack": True},
    )
    assert one.status_code == 200, one.text
    two = client.post(
        "/api/v1/accounts",
        headers=user["h"],
        json={"platform": "fake", "runtime": "local", "runner_id": runner.runner_id, "risk_ack": True},
    )
    assert two.status_code == 200, two.text
    # 本地账号不限数量：试用套餐写的是 2 个位，第三个照样能加，用途也会存下来
    three = client.post(
        "/api/v1/accounts",
        headers=user["h"],
        json={"platform": "fake", "runtime": "local", "runner_id": runner.runner_id, "risk_ack": True, "purpose": "acquire"},
    )
    assert three.status_code == 200, three.text
    assert (one.json()["purpose"], three.json()["purpose"]) == ("both", "acquire")
    changed = client.put(f"/api/v1/accounts/{one.json()['id']}", headers=user["h"], json={"purpose": "publish"})
    assert changed.json()["purpose"] == "publish"
    sub = db.scalar(select(WorkspaceSubscription))
    sub.expire_at = utcnow() - timedelta(seconds=1)
    db.commit()
    fail = client.post(
        "/api/v1/accounts",
        headers=user["h"],
        json={"platform": "fake", "runtime": "local", "runner_id": runner.runner_id, "risk_ack": True},
    )
    assert fail.status_code == 402


def test_login_runner_offline_and_success(client, db):
    user = register_merchant(client, db, "13991000004")
    runner = FakeRunner(client, user["h"])
    runner.pair()
    account = client.post(
        "/api/v1/accounts",
        headers=user["h"],
        json={"platform": "fake", "runtime": "local", "runner_id": runner.runner_id, "risk_ack": True},
    ).json()
    row = db.get(Runner, runner.runner_id)
    row.last_seen_at = utcnow() - timedelta(minutes=5)
    db.commit()
    offline = client.post(f"/api/v1/accounts/{account['id']}/login", headers=user["h"], json={"timeout_s": 120})
    assert offline.status_code == 400
    assert offline.json()["error"]["code"] == "runner_offline"
    runner.heartbeat()
    ok = client.post(f"/api/v1/accounts/{account['id']}/login", headers=user["h"], json={"timeout_s": 120})
    assert ok.status_code == 200
    job = runner.lease()[0]
    assert job["kind"] == "login"
    assert job["lease_seconds"] == 180
    done = runner.report(job, result={"profile": {"platform_uid": "uid-1", "nickname": "昵称", "avatar_url": ""}})
    assert done.status_code == 200, done.text
    detail = client.get(f"/api/v1/accounts/{account['id']}", headers=user["h"]).json()
    assert detail["state"] == "active"
    assert detail["platform_uid"] == "uid-1"


def test_lease_rules_busy_serial_priority_run_after_other_runner(client, db):
    user = register_merchant(client, db, "13991000005")
    runner, account = make_logged_in_account(client, db, user)
    other = FakeRunner(client, user["h"], "另一个")
    other.pair()
    account_row = db.get(PlatformAccount, account["id"])
    enqueue(db, kind=consts.KIND_SEARCH, account=account_row, payload={"keyword": "a", "limit": 1, "sort": "general"})
    enqueue(db, kind=consts.KIND_CHECK_SESSION, account=account_row, payload={})
    db.commit()
    assert other.lease() == []
    assert runner.lease(busy_accounts=[account["id"]]) == []
    first = runner.lease(max_jobs=5)
    assert len(first) == 1
    assert first[0]["kind"] == consts.KIND_CHECK_SESSION
    assert runner.lease(max_jobs=5) == []


def test_lease_lost_and_idempotent_result(client, db):
    user = register_merchant(client, db, "13991000006")
    runner, account = make_logged_in_account(client, db, user)
    account_row = db.get(PlatformAccount, account["id"])
    enqueue(db, kind=consts.KIND_CHECK_SESSION, account=account_row, payload={})
    db.commit()
    job = runner.lease()[0]
    bad = {**job, "lease_token": "wrong"}
    lost = runner.report(bad, result={"logged_in": True})
    assert lost.status_code == 409
    ok = runner.report(job, result={"logged_in": True, "profile": {"platform_uid": "uid-a"}})
    assert ok.status_code == 200
    again = runner.report(job, result={"logged_in": True, "profile": {"platform_uid": "uid-a"}})
    assert again.status_code == 200


def test_heartbeat_extends_lease_and_cancel(client, db):
    user = register_merchant(client, db, "13991000007")
    runner, account = make_logged_in_account(client, db, user)
    account_row = db.get(PlatformAccount, account["id"])
    enqueue(db, kind=consts.KIND_CHECK_SESSION, account=account_row, payload={})
    db.commit()
    job = runner.lease()[0]
    row = db.get(Job, job["id"])
    row.lease_expires_at = utcnow() + timedelta(seconds=5)
    db.commit()
    start = utcnow()
    hb = runner.heartbeat([job["id"], 999999])
    db.refresh(row)
    assert row.lease_expires_at >= start + timedelta(seconds=55)
    assert 999999 in hb["cancel"]


def test_common_risk_error_pauses_account_and_cancels_write(client, db):
    user = register_merchant(client, db, "13991000008")
    runner, account = make_logged_in_account(client, db, user)
    account_row = db.get(PlatformAccount, account["id"])
    action = OutreachAction(
        workspace_id=account_row.workspace_id,
        account_id=account_row.id,
        platform=account_row.platform,
        kind=consts.ACTION_KIND_REPLY,
        origin=consts.ORIGIN_OUTREACH,
        target_uid="u1",
        text="hi",
        state=consts.ACTION_QUEUED,
    )
    db.add(action)
    db.flush()
    enqueue(
        db,
        kind=consts.KIND_REPLY_COMMENT,
        account=account_row,
        payload={"action_id": action.id},
        ref_type="action",
        ref_id=action.id,
        run_after=utcnow() + timedelta(minutes=5),
    )
    enqueue(db, kind=consts.KIND_CHECK_SESSION, account=account_row, payload={})
    db.commit()
    job = runner.lease()[0]
    res = runner.report(job, status="failed", error_code=consts.ERR_CAPTCHA, error="验证码")
    assert res.status_code == 200, res.text
    db.refresh(account_row)
    db.refresh(action)
    assert account_row.state == consts.ACCOUNT_RISK_PAUSED
    assert action.state == consts.ACTION_APPROVED


def test_read_retry_and_lease_expiry_write_uncertain(client, db):
    user = register_merchant(client, db, "13991000009")
    runner, account = make_logged_in_account(client, db, user)
    account_row = db.get(PlatformAccount, account["id"])
    read = enqueue(db, kind=consts.KIND_SEARCH, account=account_row, payload={"keyword": "a", "limit": 1, "sort": "general"})
    action = OutreachAction(
        workspace_id=account_row.workspace_id,
        account_id=account_row.id,
        platform=account_row.platform,
        kind=consts.ACTION_KIND_REPLY,
        origin=consts.ORIGIN_OUTREACH,
        target_uid="u2",
        text="hi",
        state=consts.ACTION_QUEUED,
    )
    db.add(action)
    db.flush()
    write = enqueue(
        db,
        kind=consts.KIND_REPLY_COMMENT,
        account=account_row,
        payload={"action_id": action.id},
        ref_type="action",
        ref_id=action.id,
    )
    db.commit()
    read_job = runner.lease()[0]
    retry = runner.report(read_job, status="failed", error_code=consts.ERR_NETWORK, error="断网")
    assert retry.status_code == 200
    db.refresh(read)
    assert read.status == consts.JOB_QUEUED
    write.status = consts.JOB_LEASED
    write.lease_token = "x"
    write.leased_at = utcnow() - timedelta(minutes=10)
    write.lease_expires_at = utcnow() - timedelta(seconds=1)
    db.commit()
    assert job_mk_leases(db) >= 1
    db.refresh(write)
    db.refresh(action)
    assert write.status == consts.JOB_UNCERTAIN
    assert action.state == consts.ACTION_UNCERTAIN


def test_limits_warmup_and_isolation(client, db):
    user = register_merchant(client, db, "13991000010")
    _, account = make_logged_in_account(client, db, user)
    patch = client.put(
        f"/api/v1/accounts/{account['id']}",
        headers=user["h"],
        json={"limits": {"daily_reply": 10, "daily_comment": 8, "daily_dm": 6, "min_gap_s": 120, "max_gap_s": 200}},
    )
    assert patch.status_code == 200, patch.text
    data = patch.json()
    assert data["caps_today"] == {"reply": 3, "comment": 3, "dm": 3, "publish": 3}
    bad = client.put(f"/api/v1/accounts/{account['id']}", headers=user["h"], json={"limits": {"min_gap_s": 10}})
    assert bad.status_code == 400
    other = register_merchant(client, db, "13991000011")
    missing = client.get(f"/api/v1/accounts/{account['id']}", headers=other["h"])
    assert missing.status_code == 404


def test_admin_permissions_and_selectors(client, db):
    user = register_merchant(client, db, "13991000012")
    denied = client.get("/api/v1/admin/jobs", headers=user["h"])
    assert denied.status_code == 403
    from .helpers import make_admin

    make_admin(db, user["user"]["id"])
    created = client.post(
        "/api/v1/admin/selectors",
        headers=user["h"],
        json={"platform": "fake", "config": {"login.button": "#ok"}, "note": "测试"},
    )
    assert created.status_code == 200, created.text
    rows = client.get("/api/v1/admin/selectors?platform=fake", headers=user["h"]).json()["items"]
    assert rows[0]["version"] == 1


def test_duplicate_platform_uid_sets_need_login(client, db):
    user = register_merchant(client, db, "13991000013")
    runner = FakeRunner(client, user["h"])
    runner.pair()
    runner.heartbeat()
    ids = []
    for label in ("a", "b"):
        r = client.post(
            "/api/v1/accounts",
            headers=user["h"],
            json={"platform": "fake", "runtime": "local", "runner_id": runner.runner_id, "label": label, "risk_ack": True},
        )
        assert r.status_code == 200, r.text
        ids.append(r.json()["id"])
    for account_id in ids:
        login = client.post(f"/api/v1/accounts/{account_id}/login", headers=user["h"], json={"timeout_s": 120})
        assert login.status_code == 200, login.text
        job = runner.lease()[0]
        done = runner.report(job, result={"profile": {"platform_uid": "same-uid", "nickname": "同号", "avatar_url": ""}})
        assert done.status_code == 200, done.text
    second = client.get(f"/api/v1/accounts/{ids[1]}", headers=user["h"]).json()
    assert second["state"] == consts.ACCOUNT_NEED_LOGIN
    assert "已经添加过" in second["status_note"]
