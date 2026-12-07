from __future__ import annotations

from random import Random

from sqlalchemy import select

from api.mk import consts
from api.mk.jobs import job_mk_dispatch
from api.mk.models import Activity, OutreachAction, PlatformAccount

from .mk_helpers import make_logged_in_account, register_merchant


def _draft(db, account_id: int, *, kind: str = consts.ACTION_KIND_COMMENT, uid: str = "u1") -> OutreachAction:
    row = db.get(PlatformAccount, account_id)
    action = OutreachAction(
        workspace_id=row.workspace_id,
        account_id=account_id,
        platform="fake",
        kind=kind,
        origin=consts.ORIGIN_OUTREACH,
        target_uid=uid,
        target={"title": "帖子", "author": "作者", "url": f"https://fake/post/{uid}", "reason": ""},
        text="说得挺实在的",
        state=consts.ACTION_APPROVED,
    )
    db.add(action)
    db.commit()
    return action


def test_account_has_grants_with_defaults(client, db):
    user = register_merchant(client, db, "13995000001")
    _, account = make_logged_in_account(client, db, user)
    data = client.get(f"/api/v1/accounts/{account['id']}", headers=user["h"]).json()
    grants = data["grants"]
    assert set(grants) == set(consts.ACTIONS)
    assert grants["publish"]["enabled"] and grants["reply"]["enabled"]
    for action in ("browse", "like", "favorite", "follow", "comment", "dm"):
        assert grants[action]["enabled"] is False
    assert grants["reply"]["mode"] == data["mode"]
    assert grants["like"]["mode"] is None and grants["comment"]["mode"] == "review"
    assert data["grant_caps"]["browse"] == {"max": 90, "default": 20}
    assert data["routine"]["enabled"] is False
    assert data["profile_url"] is None


def test_turning_on_needs_risk_ack_and_records_time(client, db):
    user = register_merchant(client, db, "13995000002")
    _, account = make_logged_in_account(client, db, user)
    url = f"/api/v1/accounts/{account['id']}/grants"
    r = client.put(url, headers=user["h"], json={"grants": {"like": {"enabled": True}}})
    assert r.status_code == 409 and r.json()["error"]["code"] == "risk_ack_required"
    r = client.put(url, headers=user["h"], json={"grants": {"like": {"enabled": True, "daily": 20}}, "risk_ack": True})
    assert r.status_code == 200, r.text
    like = r.json()["grants"]["like"]
    assert like["enabled"] and like["daily"] == 20 and like["granted_at"]
    # 关掉再开：之前开过，不用再确认
    assert client.put(url, headers=user["h"], json={"grants": {"like": {"enabled": False}}}).status_code == 200
    assert client.put(url, headers=user["h"], json={"grants": {"like": {"enabled": True}}}).status_code == 200


def test_bad_params(client, db):
    user = register_merchant(client, db, "13995000003")
    _, account = make_logged_in_account(client, db, user)
    url = f"/api/v1/accounts/{account['id']}/grants"
    for body in (
        {"grants": {"like": {"daily": 61}}},
        {"grants": {"like": {"daily": -1}}},
        {"grants": {"teleport": {"enabled": True}}},
        {"grants": {"like": {"mode": "auto"}}},
    ):
        r = client.put(url, headers=user["h"], json=body)
        assert r.status_code == 400 and r.json()["error"]["code"] == "bad_params", body


def test_reply_and_publish_share_existing_limits(client, db):
    user = register_merchant(client, db, "13995000004")
    _, account = make_logged_in_account(client, db, user)
    url = f"/api/v1/accounts/{account['id']}/grants"
    r = client.put(url, headers=user["h"], json={"grants": {"reply": {"mode": "auto", "daily": 12}, "publish": {"daily": 2}}})
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["mode"] == "auto" and data["grants"]["reply"]["mode"] == "auto"
    assert data["limits"]["daily_reply"] == 12 and data["grants"]["reply"]["daily"] == 12
    assert data["limits"]["daily_publish"] == 2


def test_dispatch_skips_without_grant_and_counts_once_a_day(client, db):
    user = register_merchant(client, db, "13995000005")
    runner, account = make_logged_in_account(client, db, user)
    _draft(db, account["id"])
    assert job_mk_dispatch(db, rng=Random(1)) == 0
    assert job_mk_dispatch(db, rng=Random(1)) == 0
    rows = db.scalars(select(Activity).where(Activity.account_id == account["id"])).all()
    assert len(rows) == 1
    assert rows[0].state == "skipped" and rows[0].action == "comment" and rows[0].repeat == 2
    assert runner.lease() == []
    # 授权后就能发
    client.put(f"/api/v1/accounts/{account['id']}/grants", headers=user["h"], json={"grants": {"comment": {"enabled": True}}, "risk_ack": True})
    db.expire_all()
    assert job_mk_dispatch(db, rng=Random(1)) == 1
    job = runner.lease()[0]
    assert job["kind"] == consts.KIND_COMMENT
    assert job["payload"]["item"]["url"] == "https://fake/post/u1"


def test_master_switch_pauses_everything_but_publish(client, db):
    user = register_merchant(client, db, "13995000006")
    runner, account = make_logged_in_account(client, db, user)
    client.put(f"/api/v1/accounts/{account['id']}/grants", headers=user["h"], json={"grants": {"comment": {"enabled": True}}, "risk_ack": True})
    r = client.post("/api/v1/automation/pause", headers=user["h"])
    assert r.status_code == 200 and r.json()["paused"] is True and r.json()["paused_at"]
    state = client.get("/api/v1/automation", headers=user["h"]).json()
    assert state["paused"] is True and set(state["today"]) == set(consts.ACTIONS)
    _draft(db, account["id"])
    assert job_mk_dispatch(db, rng=Random(1)) == 0
    skipped = db.scalar(select(Activity).where(Activity.account_id == account["id"]))
    assert skipped.error.startswith("总开关已暂停")
    row = db.get(PlatformAccount, account["id"])
    from api.mk.grants import gate_reason

    assert gate_reason(db, row, "publish") is None
    assert gate_reason(db, row, "like")[0] == "paused"
    assert client.post("/api/v1/automation/resume", headers=user["h"]).json()["paused"] is False
    db.expire_all()
    assert job_mk_dispatch(db, rng=Random(1)) == 1


def test_platforms_list_engage_capabilities(client, db):
    caps = {row["code"]: row["capabilities"] for row in client.get("/api/v1/platforms").json()}
    for action in ("browse", "like", "favorite", "follow"):
        assert action in caps["fake"]
