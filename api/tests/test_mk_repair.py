from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import select

from api.core import site
from api.core.db import utcnow
from api.mk import consts
from api.mk.jobs import JOBS, job_mk_health, job_mk_leases
from api.mk.limits import caps_today
from api.mk.models import Job, OutreachAction, PlatformAccount, Runner
from api.mk.queue import enqueue
from api.models import Message, SiteSetting, Workspace, WorkspaceSubscription

from .mk_helpers import FakeRunner, make_logged_in_account, register_merchant


def _expire_subscription(db) -> None:
    sub = db.scalar(select(WorkspaceSubscription))
    sub.expire_at = utcnow() - timedelta(seconds=1)
    db.commit()


def _queued_action(db, account: PlatformAccount) -> OutreachAction:
    action = OutreachAction(
        workspace_id=account.workspace_id,
        account_id=account.id,
        platform=account.platform,
        kind=consts.ACTION_KIND_REPLY,
        origin=consts.ORIGIN_OUTREACH,
        target_uid=f"target-{account.id}",
        text="你好",
        state=consts.ACTION_QUEUED,
    )
    db.add(action)
    db.flush()
    return action


def test_login_failed_and_expired_sets_need_login(client, db):
    user = register_merchant(client, db, "13992000001")
    runner, account = make_logged_in_account(client, db, user)
    client.post(f"/api/v1/accounts/{account['id']}/login", headers=user["h"], json={"timeout_s": 120})
    job = runner.lease()[0]
    failed = runner.report(job, status="failed", error_code=consts.ERR_TIMEOUT, error="用户关闭了窗口")
    assert failed.status_code == 200, failed.text
    row = db.get(PlatformAccount, account["id"])
    db.refresh(row)
    assert row.state == consts.ACCOUNT_NEED_LOGIN
    assert "用户关闭了窗口" in row.status_note

    client.post(f"/api/v1/accounts/{account['id']}/login", headers=user["h"], json={"timeout_s": 120})
    job2 = runner.lease()[0]
    db.expire_all()
    leased = db.get(Job, job2["id"])
    leased.lease_expires_at = utcnow() - timedelta(seconds=1)
    db.commit()
    job_mk_leases(db)
    db.refresh(row)
    assert row.state == consts.ACCOUNT_NEED_LOGIN


def test_check_session_does_not_reactivate_paused_or_removed_and_logged_out_cancels_writes(client, db):
    user = register_merchant(client, db, "13992000002")
    runner, account = make_logged_in_account(client, db, user)
    account_row = db.get(PlatformAccount, account["id"])
    account_row.state = consts.ACCOUNT_PAUSED
    db.commit()
    job = enqueue(db, kind=consts.KIND_CHECK_SESSION, account=account_row, payload={})
    db.commit()
    leased = runner.lease()[0]
    assert leased["id"] == job.id
    assert runner.report(leased, result={"logged_in": True, "profile": {"platform_uid": "paused"}}).status_code == 200
    db.refresh(account_row)
    assert account_row.state == consts.ACCOUNT_PAUSED

    account_row.state = consts.ACCOUNT_ACTIVE
    action = _queued_action(db, account_row)
    enqueue(
        db,
        kind=consts.KIND_REPLY_COMMENT,
        account=account_row,
        payload={"action_id": action.id},
        ref_type="action",
        ref_id=action.id,
        run_after=utcnow() + timedelta(minutes=5),
    )
    check = enqueue(db, kind=consts.KIND_CHECK_SESSION, account=account_row, payload={})
    db.commit()
    leased2 = runner.lease()[0]
    assert leased2["id"] == check.id
    assert runner.report(leased2, result={"logged_in": False}).status_code == 200
    db.refresh(account_row)
    db.refresh(action)
    assert account_row.state == consts.ACCOUNT_NEED_LOGIN
    assert action.state == consts.ACTION_APPROVED

    account_row.state = consts.ACCOUNT_REMOVED
    account_row.platform_uid = "old"
    removed_check = enqueue(db, kind=consts.KIND_CHECK_SESSION, account=account_row, payload={})
    db.commit()
    removed_check.status = consts.JOB_LEASED
    removed_check.lease_token = "removed"
    removed_check.leased_at = utcnow()
    removed_check.lease_expires_at = utcnow() + timedelta(minutes=2)
    db.commit()
    res = client.post(
        f"/api/v1/runner/jobs/{removed_check.id}/result",
        headers=runner.h,
        json={"lease_token": "removed", "status": "done", "result": {"logged_in": True, "profile": {"platform_uid": "new"}}},
    )
    assert res.status_code == 200, res.text
    db.refresh(account_row)
    assert account_row.state == consts.ACCOUNT_REMOVED
    assert account_row.platform_uid == "old"


def test_check_session_can_be_enqueued_after_previous_finished(client, db):
    user = register_merchant(client, db, "13992000003")
    runner, account = make_logged_in_account(client, db, user)
    first = client.post(f"/api/v1/accounts/{account['id']}/check", headers=user["h"])
    assert first.status_code == 200, first.text
    job = runner.lease()[0]
    assert runner.report(job, result={"logged_in": True}).status_code == 200
    second = client.post(f"/api/v1/accounts/{account['id']}/check", headers=user["h"])
    assert second.status_code == 200, second.text
    assert second.json()["job_id"] != first.json()["job_id"]


def test_caps_today_respects_injected_utc_time_and_never_raises_limit(client, db):
    user = register_merchant(client, db, "13992000004")
    _, account = make_logged_in_account(client, db, user)
    row = db.get(PlatformAccount, account["id"])
    row.limits = {"daily_reply": 2, "daily_comment": 1, "daily_dm": 0}
    row.warmup_from = datetime(2026, 1, 1, 16, 30)
    db.commit()
    caps = caps_today(db, row, datetime(2026, 1, 2, 1, 0))
    assert caps == {"reply": 2, "comment": 1, "dm": 0, "publish": 3}
    later = caps_today(db, row, datetime(2026, 1, 10, 1, 0))
    assert later == {"reply": 2, "comment": 1, "dm": 0, "publish": 3}


def test_pause_delete_and_runner_rename_allowed_after_subscription_expired(client, db):
    user = register_merchant(client, db, "13992000005")
    runner, account = make_logged_in_account(client, db, user)
    _expire_subscription(db)
    rename = client.put(f"/api/v1/runners/{runner.runner_id}", headers=user["h"], json={"name": "新名字"})
    assert rename.status_code == 200, rename.text
    pause = client.post(f"/api/v1/accounts/{account['id']}/pause", headers=user["h"])
    assert pause.status_code == 200, pause.text
    resume = client.post(f"/api/v1/accounts/{account['id']}/resume", headers=user["h"])
    assert resume.status_code == 402
    delete = client.delete(f"/api/v1/accounts/{account['id']}", headers=user["h"])
    assert delete.status_code == 200, delete.text


def test_relogin_cancels_leased_login_and_heartbeat_tells_runner_to_cancel(client, db):
    user = register_merchant(client, db, "13992000006")
    runner, account = make_logged_in_account(client, db, user)
    first = client.post(f"/api/v1/accounts/{account['id']}/login", headers=user["h"], json={"timeout_s": 120})
    assert first.status_code == 200
    leased = runner.lease()[0]
    second = client.post(f"/api/v1/accounts/{account['id']}/login", headers=user["h"], json={"timeout_s": 120})
    assert second.status_code == 200
    hb = runner.heartbeat([leased["id"]])
    assert leased["id"] in hb["cancel"]
    new_job = runner.lease()[0]
    assert new_job["id"] == second.json()["job_id"]


def test_uncertain_write_accepts_late_final_result_with_same_token(client, db):
    user = register_merchant(client, db, "13992000007")
    runner, account = make_logged_in_account(client, db, user)
    account_row = db.get(PlatformAccount, account["id"])
    action = _queued_action(db, account_row)
    job = enqueue(
        db,
        kind=consts.KIND_REPLY_COMMENT,
        account=account_row,
        payload={"action_id": action.id},
        ref_type="action",
        ref_id=action.id,
    )
    db.commit()
    leased = runner.lease()[0]
    row = db.get(Job, job.id)
    row.lease_expires_at = utcnow() - timedelta(seconds=1)
    db.commit()
    job_mk_leases(db)
    assert db.get(Job, job.id).status == consts.JOB_UNCERTAIN
    late = runner.report(leased, status="done", result={"state": "sent", "platform_ref": "ok"})
    assert late.status_code == 200, late.text
    db.refresh(row)
    assert row.status == consts.JOB_DONE


def test_mk_cleanup_is_registered():
    assert "mk_cleanup" in JOBS


def test_mk_health_skips_inactive_subscription_and_only_recent_offline_notifies(client, db):
    user = register_merchant(client, db, "13992000008")
    runner, account = make_logged_in_account(client, db, user)
    account_row = db.get(PlatformAccount, account["id"])
    account_row.last_check_at = utcnow() - timedelta(hours=7)
    _expire_subscription(db)
    assert job_mk_health(db) == 0
    assert db.scalar(select(Job).where(Job.kind == consts.KIND_CHECK_SESSION)) is None

    sub = db.scalar(select(WorkspaceSubscription))
    sub.expire_at = utcnow() + timedelta(days=1)
    runner_row = db.get(Runner, runner.runner_id)
    runner_row.last_seen_at = utcnow() - timedelta(minutes=11)
    db.commit()
    assert job_mk_health(db) == 0
    assert db.scalar(select(Message).where(Message.kind == "marketing")) is not None
    old_count = len(db.scalars(select(Message)).all())
    runner_row.last_seen_at = utcnow() - timedelta(days=2)
    db.commit()
    assert job_mk_health(db) == 0
    assert len(db.scalars(select(Message)).all()) == old_count


def test_artifact_upload_rejects_kind_mime_header_and_size(client, db):
    user = register_merchant(client, db, "13992000009")
    runner, account = make_logged_in_account(client, db, user)
    account_row = db.get(PlatformAccount, account["id"])
    enqueue(db, kind=consts.KIND_CHECK_SESSION, account=account_row, payload={})
    db.commit()
    job = runner.lease()[0]
    bad_kind = client.post(
        "/api/v1/runner/artifacts",
        headers=runner.h,
        data={"job_id": str(job["id"]), "lease_token": job["lease_token"], "kind": "other"},
        files={"file": ("shot.jpg", b"\xff\xd8\xff\xd9", "image/jpeg")},
    )
    assert bad_kind.status_code == 400
    bad_header = client.post(
        "/api/v1/runner/artifacts",
        headers=runner.h,
        data={"job_id": str(job["id"]), "lease_token": job["lease_token"], "kind": "screenshot"},
        files={"file": ("shot.jpg", b"not-jpeg", "image/jpeg")},
    )
    assert bad_header.status_code == 400
    too_big = runner.upload_jpeg(job, b"\xff\xd8" + b"x" * (2 * 1024 * 1024 + 1))
    assert too_big.status_code == 400


def test_pair_rate_limit_blocks_bruteforce(client, db):
    for _ in range(20):
        client.post("/api/v1/runner/pair", json={"code": "BAD-CODE", "name": "x"})
    blocked = client.post("/api/v1/runner/pair", json={"code": "BAD-CODE", "name": "x"})
    assert blocked.status_code == 429


def test_limits_null_removes_custom_value(client, db):
    user = register_merchant(client, db, "13992000010")
    _, account = make_logged_in_account(client, db, user)
    set_limit = client.put(
        f"/api/v1/accounts/{account['id']}",
        headers=user["h"],
        json={"limits": {"daily_reply": 20, "min_gap_s": 120, "max_gap_s": 300}},
    )
    assert set_limit.status_code == 200, set_limit.text
    clear = client.put(f"/api/v1/accounts/{account['id']}", headers=user["h"], json={"limits": {"daily_reply": None}})
    assert clear.status_code == 200, clear.text
    assert "daily_reply" not in clear.json()["limits_custom"]


def test_admin_jobs_include_payload_result_and_related_names(client, db):
    user = register_merchant(client, db, "13992000011")
    runner, account = make_logged_in_account(client, db, user)
    from .helpers import make_admin

    make_admin(db, user["user"]["id"])
    account_row = db.get(PlatformAccount, account["id"])
    account_row.nickname = "账号昵称"
    job = enqueue(db, kind=consts.KIND_CHECK_SESSION, account=account_row, payload={"hello": "world"})
    job.result = {"ok": True}
    db.commit()
    item = client.get("/api/v1/admin/jobs", headers=user["h"]).json()["items"][0]
    assert item["payload"] == {"hello": "world"}
    assert item["result"] == {"ok": True}
    assert item["platform"] == "fake"
    assert item["account_nickname"] == "账号昵称"
    assert item["runner_name"] == runner.name


def test_risk_ack_required_again_when_version_increases(client, db):
    user = register_merchant(client, db, "13992000012")
    runner = FakeRunner(client, user["h"])
    runner.pair()
    ok = client.post(
        "/api/v1/accounts",
        headers=user["h"],
        json={"platform": "fake", "runtime": "local", "runner_id": runner.runner_id, "risk_ack": True},
    )
    assert ok.status_code == 200, ok.text
    risk = site.get(db, "risk")
    risk["version"] = int(risk["version"]) + 1
    site.put(db, "risk", risk)
    db.commit()
    fail = client.post(
        "/api/v1/accounts",
        headers=user["h"],
        json={"platform": "fake", "runtime": "local", "runner_id": runner.runner_id},
    )
    assert fail.status_code == 409


def test_disabled_runner_cannot_use_any_runner_api(client, db):
    user = register_merchant(client, db, "13992000013")
    runner = FakeRunner(client, user["h"])
    runner.pair()
    row = db.get(Runner, runner.runner_id)
    row.enabled = False
    db.commit()
    assert client.post("/api/v1/runner/heartbeat", headers=runner.h, json={"running": [], "open_accounts": []}).status_code == 401
    assert client.post("/api/v1/runner/jobs/lease", headers=runner.h, json={"max": 1, "wait": 0}).status_code == 401


def test_other_runner_cannot_report_or_upload_artifact_for_job(client, db):
    user = register_merchant(client, db, "13992000014")
    runner, account = make_logged_in_account(client, db, user)
    other = FakeRunner(client, user["h"], "其他执行端")
    other.pair()
    account_row = db.get(PlatformAccount, account["id"])
    enqueue(db, kind=consts.KIND_CHECK_SESSION, account=account_row, payload={})
    db.commit()
    job = runner.lease()[0]
    assert other.report(job, result={"logged_in": True}).status_code == 404
    upload = other.upload_jpeg(job)
    assert upload.status_code in (404, 409)
