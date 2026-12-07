from __future__ import annotations

import base64

from sqlalchemy import select

from api.mk import consts
from api.mk.models import Job, PlatformAccount

from .mk_helpers import FakeRunner, register_merchant

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64


def _start_login(client, user):
    runner = FakeRunner(client, user["h"])
    runner.pair()
    runner.heartbeat()
    account = client.post(
        "/api/v1/accounts",
        headers=user["h"],
        json={"platform": "fake", "runtime": "local", "runner_id": runner.runner_id, "label": "号", "risk_ack": True},
    ).json()
    assert client.post(f"/api/v1/accounts/{account['id']}/login", headers=user["h"], json={"timeout_s": 120}).status_code == 200
    return runner, account, runner.lease()[0]


def _progress(client, runner, job, **body):
    return client.post(f"/api/v1/runner/jobs/{job['id']}/progress", headers=runner.h, json={"lease_token": job["lease_token"], **body})


def _login(client, user, account):
    return client.get(f"/api/v1/accounts/{account['id']}", headers=user["h"]).json()["login"]


def test_qr_shows_on_web_and_clears_when_done(client, db):
    user = register_merchant(client, db, "13998000001")
    runner, account, job = _start_login(client, user)
    assert _login(client, user, account)["stage"] == "opening"
    assert _progress(client, runner, job, stage="opening", surface="creator").status_code == 200
    r = _progress(client, runner, job, stage="qr", surface="creator", qr_png_base64=base64.b64encode(PNG).decode())
    assert r.status_code == 200, r.text
    login = _login(client, user, account)
    assert login["stage"] == "qr"
    assert login["qr"]["image"].startswith("data:image/png;base64,")
    assert login["qr"]["surface"] == "creator" and login["qr"]["expires_at"]
    # 找不到二维码：报一次不带图的 qr，界面退回「去电脑上扫」
    _progress(client, runner, job, stage="scanned")
    assert _login(client, user, account)["qr"] is None
    result = {"profile": {"platform_uid": "uid-1", "nickname": "号", "avatar_url": "", "extra": {"surfaces": {"creator": True, "web": True}, "profile_url": "https://fake/user/uid-1"}}}
    assert runner.report(job, result=result).status_code == 200
    login = _login(client, user, account)
    assert login["stage"] == "done" and login["qr"] is None
    db.expire_all()
    assert db.scalar(select(Job).where(Job.id == job["id"])).progress is None
    assert db.get(PlatformAccount, account["id"]).profile_url == "https://fake/user/uid-1"
    assert client.get(f"/api/v1/accounts/{account['id']}", headers=user["h"]).json()["profile_url"] == "https://fake/user/uid-1"


def test_progress_rejects_bad_input(client, db):
    user = register_merchant(client, db, "13998000002")
    runner, account, job = _start_login(client, user)
    bad = client.post(f"/api/v1/runner/jobs/{job['id']}/progress", headers=runner.h, json={"lease_token": "nope", "stage": "qr"})
    assert bad.status_code == 409 and bad.json()["error"]["code"] == "lease_lost"
    assert _progress(client, runner, job, stage="qr", qr_png_base64=base64.b64encode(b"GIF89a....").decode()).status_code == 400
    assert _progress(client, runner, job, stage="qr", qr_png_base64="not base64!!").status_code == 400
    assert _progress(client, runner, job, stage="done").status_code == 422
    runner.report(job, status="failed", error_code="timeout", error="没扫")
    login = _login(client, user, account)
    assert login["stage"] == "failed" and login["qr"] is None
    assert _progress(client, runner, job, stage="qr").status_code == 409


def test_non_url_profile_is_ignored(client, db):
    user = register_merchant(client, db, "13998000003")
    runner, account, job = _start_login(client, user)
    result = {"profile": {"platform_uid": "uid-2", "nickname": "号", "avatar_url": "", "extra": {"profile_url": "javascript:alert(1)"}}}
    assert runner.report(job, result=result).status_code == 200
    db.expire_all()
    row = db.get(PlatformAccount, account["id"])
    assert row.state == consts.ACCOUNT_ACTIVE and row.profile_url is None
